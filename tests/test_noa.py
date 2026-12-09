"""FAA Notifications of Availability: parsing, download and the standards query.

The fixture is synthetic (invented standards and notes) in the GPO XML layout
of the real Federal Register documents.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx
import pytest
import yaml

from easa_erules import api
from easa_erules.contract import Status, ToolError
from easa_erules.noa import fetch_noa, parse_noa
from easa_erules.sources.registry import get_source

FIXTURE = Path("tests/fixtures/fr-noa-sample.xml")
SOURCE_ID = "faa-lsa-standards"


def test_tables_are_read_per_category():
    doc = parse_noa(FIXTURE)
    assert doc.document_number == "2099-00001"
    assert doc.unread == []
    [airplane] = doc.categories
    assert airplane.category == "Airplanes"
    assert airplane.integration_standard == "F9000-26a"
    assert [(s.designation, s.number, s.edition, s.reapproved) for s in airplane.standards] == [
        ("F9001-12 (2022)", "F9001", "12", "2022"),
        ("F9002-26", "F9002", "26", None),
        ("F9003-26b", "F9003", "26b", None),
    ]
    assert airplane.standards[0].title == "Standard Specification for Example Parachutes"
    assert airplane.standards[1].notes == ["5"]


def test_side_by_side_rows_cells_and_text_entries():
    [airplane] = parse_noa(FIXTURE).categories
    regs = {r.section: r for r in airplane.regulations}
    assert list(regs) == ["§ 21.190(c)", "§ 22.110", "§ 22.115", "§ 22.180"]
    # Two standards in one cell, then a continuation row.
    assert [s.designation for s in regs["§ 21.190(c)"].standards] == [
        "F9001-12 (2022)", "F9002-26", "F9003-26b",
    ]
    assert regs["§ 21.190(c)"].caption == "Application for an example certificate"
    assert regs["§ 22.110"].standards[0].notes == ["14"]
    # What the FAA prints instead of a standard is kept, verbatim.
    assert regs["§ 22.115"].standards == [] and regs["§ 22.115"].text == "N/A."
    assert regs["§ 22.180"].text.startswith("No consensus standard has been accepted")


def test_notes_from_tables_and_footnotes_but_not_body_text():
    notes = parse_noa(FIXTURE).notes
    assert notes == {
        "1": "Example footnote on the integration standard.",
        "5": "Example note: F9002-26 is optional.",
        "14": "Example: F9003-26b is part of the MOC for § 22.110.",
        "15": "Example second footnote in the same block.",
    }


# --------------------------------------------------------------------------
# Download (mocked Federal Register)
# --------------------------------------------------------------------------


def _mock_fr(monkeypatch: pytest.MonkeyPatch, *, agency: str = "federal-aviation-administration",
             xml: bytes | None = None, xml_url: str | None = None) -> None:
    payload = xml if xml is not None else FIXTURE.read_bytes()
    url = xml_url or "https://www.federalregister.gov/documents/full_text/xml/2099/07/01/2099-00001.xml"

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/api/v1/documents/2099-00001.json"):
            return httpx.Response(200, json={
                "agencies": [{"slug": agency}],
                "citation": "99 FR 1",
                "title": "Example NOA",
                "type": "Rule",
                "publication_date": "2099-07-01",
                "effective_on": "2099-07-01",
                "docket_ids": ["Docket No. FAA-2099-0001"],
                "html_url": "https://www.federalregister.gov/d/2099-00001",
                "pdf_url": "https://www.govinfo.gov/example.pdf",
                "full_text_xml_url": url,
            })
        if str(request.url) == url:
            return httpx.Response(200, content=payload)
        return httpx.Response(404)

    real_client = httpx.Client

    def client(**kwargs):
        kwargs.pop("transport", None)
        return real_client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(httpx, "Client", client)


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    return tmp_path


def test_fetch_caches_with_federal_register_provenance(cache: Path, monkeypatch: pytest.MonkeyPatch):
    _mock_fr(monkeypatch)
    entry = get_source(SOURCE_ID)
    path = fetch_noa(entry, version="2099-00001")
    meta = yaml.safe_load((path.parent / "meta.yaml").read_text(encoding="utf-8"))
    assert meta["version"] == {"label": "99 FR 1 (FR Doc. 2099-00001)", "slug": "2099-00001"}
    assert meta["source"]["federal_register"]["docket_ids"] == ["Docket No. FAA-2099-0001"]
    assert meta["integrity"]["sha256"] == hashlib.sha256(FIXTURE.read_bytes()).hexdigest()
    # Pinned: the latest copy is left alone.
    assert not (cache / SOURCE_ID / "latest").exists()


@pytest.mark.parametrize(
    "kwargs,message",
    [
        ({"agency": "another-agency"}, "not an FAA document"),
        ({"xml_url": "https://example.invalid/x.xml"}, "Unexpected download location"),
        ({"xml": b"<RULE><SUBJECT>x</SUBJECT></RULE>"}, "no accepted-standards tables"),
    ],
)
def test_fetch_refuses_what_it_cannot_trust(cache: Path, monkeypatch: pytest.MonkeyPatch,
                                            kwargs: dict, message: str):
    _mock_fr(monkeypatch, **kwargs)
    with pytest.raises(ValueError, match=message):
        fetch_noa(get_source(SOURCE_ID), version="2099-00001")
    assert not (cache / SOURCE_ID / "versions" / "2099-00001").exists()


def test_version_must_be_a_document_number(cache: Path):
    with pytest.raises(ValueError, match="Federal Register document numbers"):
        fetch_noa(get_source(SOURCE_ID), version="amendment-1")


# --------------------------------------------------------------------------
# Query through `standards`
# --------------------------------------------------------------------------


def _cached(root: Path, data: bytes | None = None) -> None:
    data = data if data is not None else FIXTURE.read_bytes()
    meta = {
        "document": SOURCE_ID,
        "authority": "FAA",
        "version": {"label": "99 FR 1 (FR Doc. 2099-00001)", "slug": "2099-00001"},
        "source": {"federal_register": {"document_number": "2099-00001", "citation": "99 FR 1"}},
        "integrity": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
    }
    for directory in (root / SOURCE_ID / "versions" / "2099-00001", root / SOURCE_ID):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "source.xml").write_bytes(data)
        (directory / "meta.yaml").write_text(yaml.safe_dump(meta), encoding="utf-8")
    (root / SOURCE_ID / "latest").write_text("2099-00001\n", encoding="utf-8")


def test_standard_lists_categories_sections_and_notes(cache: Path):
    _cached(cache)
    result = api.find_standards("F9003", regulation=SOURCE_ID)
    assert result["status"] == "ok"
    assert result["source"]["amendment"] == "99 FR 1 (FR Doc. 2099-00001)"
    assert result["federal_register"]["citation"] == "99 FR 1"
    [category] = result["categories"]
    [standard] = category["standards"]
    assert standard["sections"] == ["§ 21.190(c)", "§ 22.110"]
    assert standard["section_notes"] == [{"section": "§ 22.110", "notes": ["14"]}]
    assert result["notes"] == {"14": "Example: F9003-26b is part of the MOC for § 22.110."}
    assert set(result["all_notes"]) == {"1", "5", "14", "15"}


def test_section_query_keeps_text_entries(cache: Path):
    _cached(cache)
    result = api.find_standards(regulation=SOURCE_ID, rule="22.115")
    [category] = result["categories"]
    assert category["regulations"] == [
        {"section": "§ 22.115", "caption": "Powered-Lift: minimum safe speed",
         "standards": [], "text": "N/A."}
    ]
    prefix = api.find_standards(regulation=SOURCE_ID, rule="§ 21.190")
    assert [r["section"] for r in prefix["categories"][0]["regulations"]] == ["§ 21.190(c)"]


def test_edition_filter_and_no_match(cache: Path):
    _cached(cache)
    assert api.find_standards("F9003-26b", regulation=SOURCE_ID)["total"] == 1
    assert api.find_standards("F9003-25", regulation=SOURCE_ID)["status"] == "no_match"
    assert api.find_standards("F9999", regulation=SOURCE_ID)["status"] == "no_match"


def test_other_commands_refuse_the_list(cache: Path):
    _cached(cache)
    with pytest.raises(ToolError) as exc:
        api.extract_rule(SOURCE_ID, "§ 22.110")
    assert "standards --doc" in exc.value.message


def test_not_cached(cache: Path):
    with pytest.raises(ToolError) as exc:
        api.find_standards("F9003", regulation=SOURCE_ID)
    assert exc.value.status is Status.NOT_CACHED


def test_cli_text_and_json(cache: Path):
    from typer.testing import CliRunner

    from easa_erules.cli import app

    _cached(cache)
    runner = CliRunner()
    out = runner.invoke(app, ["standards", "F9003", "--doc", SOURCE_ID, "--json"])
    assert out.exit_code == 0, out.output
    assert json.loads(out.output)["total"] == 1
    out = runner.invoke(app, ["standards", "--doc", SOURCE_ID, "--rule", "22.110"])
    assert out.exit_code == 0, out.output
    assert "F9003-26b" in out.output and "note 14" in out.output


@pytest.mark.parametrize("doc_id,line", [
    ("far-23", "eCFR: title 14, part 23"),
    (SOURCE_ID, "Federal Register documents: 2026-14298"),
    ("cs-vla", "Landing page: https://"),
])
def test_info_for_every_kind_of_entry(cache: Path, doc_id: str, line: str):
    from typer.testing import CliRunner

    from easa_erules.cli import app

    out = CliRunner().invoke(app, ["info", doc_id], env={"COLUMNS": "200"})
    assert out.exit_code == 0, out.output
    assert line in out.output


# --------------------------------------------------------------------------
# compare: the same standard number on the EASA and the FAA side (B3)
# --------------------------------------------------------------------------


@pytest.fixture
def both_sides(cache: Path) -> Path:
    """cs-vla citing ASTM F2245-12d; an FAA notice listing F2245-26b."""
    import test_standards

    api.clear_memory_cache()
    test_standards._cached(
        cache, "amendment-1",
        test_standards.FIXTURE.read_bytes().replace(b"</w:body>", test_standards.AMC_TOPIC),
    )
    _cached(cache, FIXTURE.read_bytes().replace(b"F9003", b"F2245"))
    yield cache
    api.clear_memory_cache()


def test_easa_result_gets_the_faa_side(both_sides: Path):
    result = api.find_standards("F2245", regulation="cs-vla", compare=True)
    shared = result["shared"]
    assert shared["relation"] == "shared standard"
    assert "not that a CS paragraph and a 14 CFR section are equivalent" in shared["note"]
    assert shared["other_side"] == "faa"
    [item] = shared["standards"]
    [faa] = item["faa"]
    # Both editions as printed, side by side; nothing says they are the same.
    assert result["summary"][0]["editions"] == ["12d"]
    assert (faa["designation"], faa["edition"], faa["category"]) == ("F2245-26b", "26b", "Airplanes")
    assert faa["sections"] == ["§ 21.190(c)", "§ 22.110"]
    assert faa["notes"] == {"14": "Example: F2245-26b is part of the MOC for § 22.110."}
    assert shared["only_this_side"] == []


def test_faa_result_gets_the_easa_side(both_sides: Path):
    result = api.find_standards(regulation=SOURCE_ID, rule="22.110", compare=True)
    shared = result["shared"]
    assert shared["other_side"] == "easa"
    [item] = shared["standards"]
    [easa] = item["easa"]
    assert (easa["regulation_id"], easa["designation"]) == ("cs-vla", "ASTM F2245-12d")
    assert easa["topic"]["designation"] == "AMC1 CS-VLA.305"
    full = api.find_standards(regulation=SOURCE_ID, compare=True)["shared"]
    assert full["only_this_side"] == ["F9001", "F9002"]
    # Publications not cached are named, never silently skipped.
    assert "easa_not_searched" in full["warnings"]


def test_one_side_only_and_faa_not_cached(cache: Path):
    import test_standards

    test_standards._cached(
        cache, "amendment-1",
        test_standards.FIXTURE.read_bytes().replace(b"</w:body>", test_standards.AMC_TOPIC),
    )
    api.clear_memory_cache()
    shared = api.find_standards("F2245", regulation="cs-vla", compare=True)["shared"]
    assert shared["standards"] == [] and shared["only_this_side"] == ["F2245"]
    assert shared["not_searched"][0]["status"] == "not_cached"
    assert "faa_not_searched" in shared["warnings"]


def test_without_compare_there_is_no_shared_block(both_sides: Path):
    assert "shared" not in api.find_standards("F2245", regulation="cs-vla")


def test_cli_compare(both_sides: Path):
    from typer.testing import CliRunner

    from easa_erules.cli import app

    out = CliRunner().invoke(app, ["standards", "F2245", "--doc", "cs-vla", "--compare"],
                             env={"COLUMNS": "200"})
    assert out.exit_code == 0, out.output
    assert "Shared standards" in out.output and "F2245-26b" in out.output
    assert "not that a CS paragraph" in out.output
