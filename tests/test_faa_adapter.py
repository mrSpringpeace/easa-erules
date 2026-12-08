"""FAA eCFR adapter — same AST, same contract, different authority."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

from easa_erules import api
from easa_erules.adapters import get_adapter
from easa_erules.adapters.faa import FaaEcfrAdapter
from easa_erules.model import ParagraphNode, RegulationRequirement, RegulationSection
from easa_erules.parsing import is_ecfr_xml, parse_any

LIVE = os.environ.get("EASA_ERULES_LIVE", "").strip() in {"1", "true", "yes"}

ECFR_TABLE_SAMPLE = """<?xml version="1.0"?>
<DIV8 N="25.1517" TYPE="SECTION" hierarchy_metadata="{&quot;citation&quot;:&quot;14 CFR 25.1517&quot;}">
<HEAD>&#xA7; 25.1517 Rough air speed.</HEAD>
<P>Compliance with &#xA7;&#xA0;25.1309 and &#xA7;&#xA7;&#xA0;25.1322, 25.1353 is required.</P>
<TABLE>
<TR><TH>Condition</TH><TH>Speed</TH></TR>
<TR><TD>Rough air</TD><TD>V_RA</TD></TR>
</TABLE>
<img src="/graphics/er01.gif"/>
</DIV8>
"""

ECFR_SAMPLE = """<?xml version="1.0"?>
<DIV6 N="A" TYPE="SUBPART" hierarchy_metadata="{&amp;quot;citation&amp;quot;:&amp;quot;14 CFR Part 23 Subpart A&amp;quot;}">
<HEAD>Subpart A&#x2014;General</HEAD>
<DIV8 N="23.2000" TYPE="SECTION" hierarchy_metadata="{&quot;citation&quot;:&quot;14 CFR 23.2000&quot;}">
<HEAD>&#xA7; 23.2000 Applicability and definitions.</HEAD>
<P>(a) This part prescribes airworthiness standards for normal category airplanes.</P>
<P><I>Continued safe flight and landing</I> means controlled flight and landing.</P>
</DIV8>
<DIV8 N="23.2005" TYPE="SECTION" hierarchy_metadata="{&quot;citation&quot;:&quot;14 CFR 23.2005&quot;}">
<HEAD>&#xA7; 23.2005 Certification of normal category airplanes.</HEAD>
<P>(a) Certification in the normal category applies to airplanes.</P>
</DIV8>
</DIV6>
"""


@pytest.fixture
def ecfr_file(tmp_path: Path) -> Path:
    path = tmp_path / "far-23.xml"
    path.write_text(ECFR_SAMPLE, encoding="utf-8")
    return path


def test_adapter_registry_returns_ecfr_adapter():
    adapter = get_adapter("faa")
    assert isinstance(adapter, FaaEcfrAdapter)
    caps = adapter.capabilities()
    assert caps.fetch and caps.parse and caps.search


def test_astm_adapter_is_gone():
    """ASTM is paywalled and cannot be redistributed — no adapter should pretend."""
    with pytest.raises(ValueError, match="Unknown authority"):
        get_adapter("astm")


def test_faa_sources_are_in_the_shared_catalog():
    ids = {s["id"] for s in get_adapter("faa").list_sources()}
    assert {"far-21", "far-23", "far-25"} <= ids

    from easa_erules.sources import get_source

    assert get_source("far23")["authority"] == "FAA"
    assert get_source("cs-vla")["authority"] == "EASA"


def test_sniffer_distinguishes_ecfr_from_ooxml(ecfr_file: Path):
    assert is_ecfr_xml(ecfr_file)
    assert not is_ecfr_xml(Path("tests/fixtures/cs-vla-sample.xml"))


def test_parses_into_the_shared_ast(ecfr_file: Path):
    result = parse_any(ecfr_file)
    doc = result.document

    assert doc.authority == "FAA"
    # One subpart container plus the two sections inside it
    assert result.source_topic_count == 3

    subparts = [c for c in doc.children if isinstance(c, RegulationSection)]
    assert len(subparts) == 1
    assert subparts[0].title == "Subpart A—General"

    rules = [c for c in subparts[0].children if isinstance(c, RegulationRequirement)]
    assert [r.designation for r in rules] == ["14 CFR 23.2000", "14 CFR 23.2005"]
    assert rules[0].title == "Applicability and definitions"

    paragraphs = [c for c in rules[0].children if isinstance(c, ParagraphNode)]
    assert len(paragraphs) == 2
    assert paragraphs[0].get_text().startswith("(a) This part prescribes")
    assert "Continued safe flight" in paragraphs[1].get_text()


def test_extract_works_through_the_normal_api(ecfr_file: Path):
    payload = api.extract_rule(str(ecfr_file), "14 CFR 23.2005")
    assert payload["status"] == "ok"
    assert payload["rule"]["rule"] == "14 CFR 23.2005"
    assert payload["source"]["sha256"]


@pytest.fixture
def ecfr_table_file(tmp_path: Path) -> Path:
    path = tmp_path / "far-25-sample.xml"
    path.write_text(ECFR_TABLE_SAMPLE, encoding="utf-8")
    return path


def test_far_citations_become_references(ecfr_table_file: Path):
    """620 citations in far-25 used to produce an empty reference graph."""
    from easa_erules.model import InternalReferenceNode

    result = parse_any(ecfr_table_file)
    refs: list[InternalReferenceNode] = []

    def walk(node: Any) -> None:
        if isinstance(node, InternalReferenceNode):
            refs.append(node)
        for child in getattr(node, "children", []) or []:
            walk(child)

    walk(result.document)
    assert [r.target_designation for r in refs] == [
        "14 CFR 25.1309",
        "14 CFR 25.1322",
        "14 CFR 25.1353",
    ]


def test_flattened_tables_are_reported_not_dropped(ecfr_table_file: Path):
    """The 'no silent content loss' rule applies to the experimental branch too."""
    result = parse_any(ecfr_table_file)

    flattened = [w for w in result.warnings if w["type"] == "table_flattened"]
    assert len(flattened) == 1
    assert flattened[0]["rows"] == 2
    assert flattened[0]["cells"] == 4
    assert flattened[0]["section"] == "14 CFR 25.1517"

    # The text survives even though the structure does not
    from easa_erules.model import ParagraphNode

    texts = []

    def walk(node: Any) -> None:
        if isinstance(node, ParagraphNode):
            texts.append(node.get_text())
        for child in getattr(node, "children", []) or []:
            walk(child)

    walk(result.document)
    assert any("Rough air | V_RA" in t for t in texts)


def test_images_are_reported_as_unknown_elements(ecfr_table_file: Path):
    result = parse_any(ecfr_table_file)
    assert [u["element"] for u in result.unknown_elements] == ["img"]
    assert "not extracted" in result.unknown_elements[0]["message"]


def test_topic_count_matches_the_source(ecfr_file: Path):
    """A mismatch is how content loss surfaces; containers count as topics."""
    from easa_erules.validation import validate_document

    result = parse_any(ecfr_file)
    report = validate_document(
        result.document,
        result.assets,
        result.references,
        source_topic_count=result.source_topic_count,
    )
    assert report.topics == result.source_topic_count
    assert not report.topic_count_mismatch


def test_designation_normalization():
    adapter = FaaEcfrAdapter()
    assert adapter.normalize_designation("§ 23.2000") == "14 CFR 23.2000"
    assert adapter.normalize_designation("FAR 23.2005") == "14 CFR 23.2005"
    assert adapter.normalize_designation("14 CFR 23.2010") == "14 CFR 23.2010"
    assert adapter.normalize_designation("") == ""


def test_fetch_rejects_a_non_date_version():
    with pytest.raises(ValueError, match="YYYY-MM-DD"):
        FaaEcfrAdapter().fetch("far-23", version="Amendment 1")


@pytest.mark.skipif(not LIVE, reason="Set EASA_ERULES_LIVE=1 for the eCFR network smoke")
def test_live_ecfr_fetch_and_query(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    payload = api.fetch_regulation("far-23")
    assert payload["status"] == "ok"

    hits = api.query_regulation("far-23", "stall speed", limit=3)
    assert hits["status"] == "ok"
    assert hits["hits"]
    assert all(h["designation"].startswith("14 CFR 23.") for h in hits["hits"])


ECFR_APPENDIX_SAMPLE = """<?xml version="1.0"?>
<DIV5 N="23" TYPE="PART">
<DIV8 N="23.2000" TYPE="SECTION" hierarchy_metadata="{&quot;citation&quot;:&quot;14 CFR 23.2000&quot;}">
<HEAD>&#xA7; 23.2000 Applicability and definitions.</HEAD>
<P>(a) This part prescribes airworthiness standards.</P>
</DIV8>
<DIV9 N="Appendix A to Part 23" TYPE="APPENDIX">
<HEAD>Appendix A to Part 23&#x2014;Instructions for Continued Airworthiness</HEAD>
<HD1>A23.1 General.</HD1>
<P>(a) This appendix specifies requirements for Instructions.</P>
</DIV9>
</DIV5>
"""


def test_appendix_keeps_its_heading(tmp_path: Path):
    """Regression: DIV9 appendices lost their heading; text landed untitled."""
    path = tmp_path / "far-23.xml"
    path.write_text(ECFR_APPENDIX_SAMPLE, encoding="utf-8")
    payload = api.extract_rule(str(path), "Appendix A to Part 23")
    assert payload["status"] == "ok"
    rule = payload["rule"]
    assert rule["title"] == "Appendix A to Part 23—Instructions for Continued Airworthiness"
    texts = [p.get("text") for p in rule["content"] if p.get("type") == "paragraph"]
    assert "(a) This appendix specifies requirements for Instructions." in texts


def test_pinned_fetch_leaves_latest_alone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Fetching an older date (for a diff) must not move "latest" back."""
    import httpx

    class FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self) -> FakeClient:
            return self

        def __exit__(self, *exc: Any) -> None:
            return None

        def get(self, url: str) -> httpx.Response:
            body = ECFR_SAMPLE.replace("normal category airplanes.", url[-30:])
            return httpx.Response(200, content=body.encode(), request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "Client", FakeClient)
    adapter = FaaEcfrAdapter()
    monkeypatch.setattr(adapter, "latest_issue_date", lambda source_id: "2026-09-15")
    adapter.fetch("far-23", cache_root=tmp_path)
    doc_dir = tmp_path / "far-23"
    latest_bytes = (doc_dir / "source.xml").read_bytes()
    adapter.fetch("far-23", version="2024-01-02", cache_root=tmp_path)
    assert (doc_dir / "latest").read_text(encoding="utf-8").strip() == "2026-09-15"
    assert (doc_dir / "source.xml").read_bytes() == latest_bytes
    assert (doc_dir / "versions" / "2024-01-02" / "source.xml").is_file()
