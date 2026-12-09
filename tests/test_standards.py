"""Industry standards cited in EASA text: collection, index and query.

All standards, titles and texts here are synthetic or generic; no content of
any standard is used.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from easa_erules import api
from easa_erules.contract import Status, ToolError
from easa_erules.model import (
    AcceptableMeansOfComplianceNode,
    ParagraphNode,
    RegulationDocument,
    RegulationRequirement,
    RegulationSection,
)
from easa_erules.model.node import HeadingNode, HyperlinkNode, InternalReferenceNode, TextNode
from easa_erules.normalize.refdetect import detect_text_references
from easa_erules.standards import (
    DISABLE_ENV,
    RELATION_AMC_TO_STANDARD,
    collect_citations,
    standard_edition,
    standards_enabled,
)

FIXTURE = Path("tests/fixtures/cs-vla-sample.xml")

AMC_TOPIC = b"""<erules:topic>
            <erules:id>AMC1 CS-VLA.305</erules:id>
            <erules:title>AMC1 CS-VLA.305 Strength and deformation</erules:title>
            <w:p><w:r><w:t>Compliance may be shown with ASTM F2245-12d.</w:t></w:r></w:p>
            <w:p><w:r><w:t>F3116/F3116M-24 Standard Specification for Example Loads</w:t></w:r></w:p>
            <w:p><w:r><w:t>7.3 Example section</w:t></w:r></w:p>
          </erules:topic>
        </w:body>"""


# --------------------------------------------------------------------------
# Building blocks
# --------------------------------------------------------------------------


def _para(*children: object) -> ParagraphNode:
    para = ParagraphNode()
    for child in children:
        para.add_child(TextNode(text=child) if isinstance(child, str) else child)
    return para


def _topic(cls: type, designation: str, *children: object, title: str = ""):
    node = cls()
    node.designation = designation
    node.title = title or designation
    node.id = designation.replace(" ", "_")
    for child in children:
        node.add_child(child)
    return node


def _doc(*children: object) -> RegulationDocument:
    doc = RegulationDocument()
    for child in children:
        doc.add_child(child)
    detect_text_references(doc, authority="EASA")
    return doc


def _std_ref(text: str, designation: str) -> InternalReferenceNode:
    ref = InternalReferenceNode(text=text, target_designation=designation)
    ref.metadata["reference_type"] = "standard"
    return ref


@pytest.mark.parametrize(
    "designation,edition",
    [
        ("ASTM F3061/F3061M-24a", "24a"),
        ("ASTM F3179-22e1", "22e1"),
        ("ASTM F2245-12d", "12d"),
        ("ASTM F3264", None),
        ("CS-23.2140", None),
    ],
)
def test_edition_is_read_from_the_citation(designation: str, edition: str | None):
    assert standard_edition(designation) == edition


def test_citations_belong_to_their_topic_and_repeats_are_counted():
    doc = _doc(
        _topic(RegulationRequirement, "CS-X.10",
               _para("comply with ASTM F2245-12d and ASTM F2245-12d again")),
        _topic(RegulationRequirement, "CS-X.15", _para("ASTM F2245 applies")),
    )
    found = [(c.topic_designation, c.designation, c.edition, c.occurrences)
             for c in collect_citations(doc, "cs-x")]
    assert found == [
        ("CS-X.10", "ASTM F2245-12d", "12d", 2),
        ("CS-X.15", "ASTM F2245", None, 1),
    ]


def test_title_only_when_it_fills_the_rest_of_the_line():
    linked = HyperlinkNode(url="https://example.invalid")
    linked.add_child(_std_ref("F3116/F3116M-24", "ASTM F3116/F3116M-24"))
    doc = _doc(
        _topic(AcceptableMeansOfComplianceNode, "AMC1 CS-X.10",
               _para(linked, " ", "Standard Specification for Example Loads"),
               _para("ASTM F2483-12, which applies to examples")),
    )
    titles = {c.number: c.title for c in collect_citations(doc, "cs-x")}
    assert titles["F3116"] == "Standard Specification for Example Loads"
    # Prose after the citation is not a title.
    assert titles["F2483"] is None


def test_standard_in_a_table_header_without_its_section():
    heading = HeadingNode()
    heading.add_child(TextNode(text="ASTM F44 F3264"))
    heading.add_child(TextNode(text=" Standard Specification for Example Aeroplanes"))
    doc = _doc(
        _topic(AcceptableMeansOfComplianceNode, "AMC1 CS-X.40",
               heading,
               _para("7.3 Example section"),
               _para("F3173/F3173M-21a Standard Specification for Example Handling")),
    )
    citations = collect_citations(doc, "cs-x")
    assert [(c.number, c.cited_text, c.edition) for c in citations] == [
        ("F3264", "ASTM F44 F3264", None),
        ("F3173", "F3173/F3173M-21a", "21a"),
    ]
    dumped = json.dumps([c.to_dict() for c in citations])
    assert "7.3" not in dumped and "Example section" not in dumped


def test_amc_to_a_standard_is_typed_from_its_designation():
    doc = _doc(
        _topic(AcceptableMeansOfComplianceNode, "AMC1 to ASTM F2245-12d Sub-chapter 6.2",
               _para("Text without a citation.")),
        _topic(AcceptableMeansOfComplianceNode, "AMC1 to ASTM F2245-12d Annex A1.1",
               _para("See ASTM F2245-12d.")),
    )
    citations = collect_citations(doc, "cs-x")
    assert [(c.cited_text, c.relation, c.occurrences) for c in citations] == [
        ("ASTM F2245-12d", RELATION_AMC_TO_STANDARD, 0),
        ("ASTM F2245-12d", RELATION_AMC_TO_STANDARD, 1),
    ]


def test_table_of_contents_cites_nothing():
    toc = RegulationSection(title="Table of contents")
    toc.add_child(_para("AMC1 to ASTM F2245-12d"))
    doc = _doc(toc, _topic(RegulationRequirement, "CS-X.10", _para("no standard")))
    assert collect_citations(doc, "cs-x") == []


# --------------------------------------------------------------------------
# Query over the cache
# --------------------------------------------------------------------------


def _cached(root: Path, slug: str, data: bytes, *, latest: bool = True) -> None:
    meta = {
        "document": "cs-vla",
        "version": {"label": slug, "slug": slug},
        "integrity": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
    }
    directory = root / "cs-vla" / "versions" / slug
    directory.mkdir(parents=True)
    (directory / "source.xml").write_bytes(data)
    (directory / "meta.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
    if latest:
        (root / "cs-vla" / "source.xml").write_bytes(data)
        (root / "cs-vla" / "meta.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
        (root / "cs-vla" / "latest").write_text(slug + "\n", encoding="utf-8")


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    monkeypatch.delenv(DISABLE_ENV, raising=False)
    api.clear_memory_cache()
    _cached(tmp_path, "amendment-1", FIXTURE.read_bytes().replace(b"</w:body>", AMC_TOPIC))
    yield tmp_path
    api.clear_memory_cache()


def test_search_over_every_cached_publication(cache: Path):
    result = api.find_standards("ASTM F2245")
    assert result["status"] == "ok"
    assert result["total"] == 1
    group = result["results"][0]
    assert group["source"]["regulation_id"] == "cs-vla"
    assert group["source"]["version_slug"] == "amendment-1"
    item = group["citations"][0]
    assert item["topic"]["designation"] == "AMC1 CS-VLA.305"
    assert (item["standard"], item["edition"], item["cited_text"]) == ("F2245", "12d", "ASTM F2245-12d")
    # The rest of the catalog is named as not searched, never silently skipped.
    missing = {entry["regulation_id"]: entry["status"] for entry in result["not_searched"]}
    assert missing["cs-23"] == "not_cached"
    assert "publications_not_searched" in result["warnings"]
    assert "local cache" in result["scope"]
    assert "source" not in result  # several publications: provenance per group


def test_summary_of_one_publication_has_no_section_text(cache: Path):
    result = api.find_standards(regulation="cs-vla")
    assert result["status"] == "ok"
    assert result["source"]["regulation_id"] == "cs-vla"
    summary = {entry["standard"]: entry for entry in result["summary"]}
    assert set(summary) == {"F2245", "F3116"}
    assert summary["F3116"]["titles"] == ["Standard Specification for Example Loads"]
    assert summary["F3116"]["editions"] == ["24"]
    assert "Example section" not in json.dumps(result)


def test_edition_given_in_the_query_filters(cache: Path):
    assert api.find_standards("F2245-12d")["total"] == 1
    assert api.find_standards("F2245", edition="20")["status"] == "no_match"


def test_unknown_standard_is_no_match_not_absence(cache: Path):
    result = api.find_standards("F9999")
    assert result["status"] == "no_match"
    assert result["searched"] == [
        {"regulation_id": "cs-vla", "amendment": result["searched"][0]["amendment"],
         "version_slug": "amendment-1", "citations": 0}
    ]


def test_rule_lists_standards_of_its_amc(cache: Path):
    result = api.find_standards(regulation="cs-vla", rule="CS-VLA.305")
    assert result["status"] == "ok"
    roles = {t["designation"]: t["role"] for t in result["topics"]}
    assert roles == {"CS-VLA.305": "rule", "AMC1 CS-VLA.305": "amc"}
    cited = [c["cited_text"] for c in result["results"][0]["citations"]]
    assert cited == ["ASTM F2245-12d", "F3116/F3116M-24"]


def test_bad_arguments_are_errors(cache: Path):
    with pytest.raises(ToolError) as exc:
        api.find_standards("CS-VLA.303")
    assert exc.value.status is Status.ERROR
    with pytest.raises(ToolError):
        api.find_standards("F2245", rule="CS-VLA.305")


def test_nothing_cached_is_not_cached(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    result = api.find_standards("F2245")
    assert result["status"] == "not_cached"
    assert result["searched"] == []


def test_named_publication_not_cached_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    with pytest.raises(ToolError) as exc:
        api.find_standards("F2245", regulation="cs-23")
    assert exc.value.status is Status.NOT_CACHED


def test_switch_turns_the_feature_off(cache: Path, monkeypatch: pytest.MonkeyPatch):
    assert standards_enabled()
    monkeypatch.setenv(DISABLE_ENV, "1")
    assert not standards_enabled()
    with pytest.raises(ToolError) as exc:
        api.find_standards("F2245")
    assert DISABLE_ENV in exc.value.message


def test_cli_json(cache: Path):
    from easa_erules.cli import app

    runner = CliRunner()
    out = runner.invoke(app, ["standards", "F2245", "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["total"] == 1
    out = runner.invoke(app, ["standards", "F2245", "--doc", "cs-23", "--json"])
    assert out.exit_code == 3
    assert json.loads(out.output)["status"] == "not_cached"
