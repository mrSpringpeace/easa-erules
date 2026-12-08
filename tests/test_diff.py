"""Amendment diff: pairing, change kinds and the output contract."""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
import yaml
from typer.testing import CliRunner

from easa_erules import api
from easa_erules.cli import app
from easa_erules.contract import Status, ToolError
from easa_erules.diff import block_ops, is_stamp

FIXTURE = Path("tests/fixtures/cs-vla-sample.xml")
BASE = FIXTURE.read_bytes()

TOPIC_307 = b"""<erules:topic>
            <erules:id>CS-VLA.307</erules:id>
            <erules:title>CS-VLA.307 Proof of structure</erules:title>
            <w:p><w:r><w:t>Compliance must be shown for each critical load condition.</w:t></w:r></w:p>
          </erules:topic>
        </w:body>"""


def _version(root: Path, slug: str, data: bytes) -> None:
    directory = root / "cs-vla" / "versions" / slug
    directory.mkdir(parents=True)
    (directory / "source.xml").write_bytes(data)
    (directory / "meta.yaml").write_text(
        yaml.safe_dump(
            {
                "document": "cs-vla",
                "version": {"label": slug, "slug": slug},
                "integrity": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
            }
        ),
        encoding="utf-8",
    )


@pytest.fixture
def cache(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    api.clear_memory_cache()
    yield tmp_path
    api.clear_memory_cache()


def _diff(cache: Path, new: bytes, **kwargs):
    _version(cache, "amendment-1", BASE)
    _version(cache, "amendment-2", new)
    return api.diff_regulation("cs-vla", "amendment-1", "amendment-2", **kwargs)


def _by_designation(result: dict) -> dict[str, dict]:
    out = {}
    for topic in result["topics"]:
        side = topic["to"] or topic["from"]
        out[side["designation"]] = topic
    return out


def test_identical_text_lists_nothing_and_counts_everything(cache: Path):
    result = _diff(cache, BASE + b"\n")
    assert result["status"] == "ok"
    assert result["topics"] == []
    assert result["summary"]["unchanged"] == result["summary"]["total"] == 2


def test_both_sides_carry_their_own_provenance(cache: Path):
    result = _diff(cache, BASE + b"\n")
    assert result["source"]["from"]["version_slug"] == "amendment-1"
    assert result["source"]["to"]["version_slug"] == "amendment-2"
    assert result["schema_version"]


def test_text_change_is_reported_with_the_changed_words(cache: Path):
    new = BASE.replace(b"factor of safety of 1.5", b"factor of safety of 2.0")
    result = _diff(cache, new)
    topic = _by_designation(result)["CS-VLA.303"]
    assert topic["change"] == "changed"
    assert topic["flags"] == ["text_changed"]
    assert topic["match"] == "erules_id"

    detail = _diff_again(cache, rule="CS-VLA.303")
    (op,) = detail["topic"]["blocks"]
    assert op["op"] == "replaced"
    assert op["words"] == [{"from": "1.5", "to": "2.0"}]
    assert "1.5" in op["from"][0]["text"] and "2.0" in op["to"][0]["text"]


def _diff_again(cache: Path, **kwargs):
    return api.diff_regulation("cs-vla", "amendment-1", "amendment-2", **kwargs)


def test_added_and_removed_topics(cache: Path):
    start = BASE.rindex(b"<erules:topic>", 0, BASE.index(b"<erules:id>CS-VLA.305"))
    end = BASE.index(b"</erules:topic>", start) + len(b"</erules:topic>")
    new = (BASE[:start] + BASE[end:]).replace(b"</w:body>", TOPIC_307, 1)
    result = _diff(cache, new)
    topics = _by_designation(result)
    assert topics["CS-VLA.305"]["change"] == "removed"
    assert topics["CS-VLA.305"]["to"] is None
    assert topics["CS-VLA.307"]["change"] == "added"
    assert topics["CS-VLA.307"]["from"] is None
    assert result["summary"]["added"] == result["summary"]["removed"] == 1

    added = _diff_again(cache, rule="CS-VLA.307")["topic"]
    assert [op["op"] for op in added["blocks"]] == ["added"]
    assert any("critical load" in b["text"] for b in added["blocks"][0]["to"])


def test_new_designation_with_same_erules_id_is_a_rename(cache: Path):
    new = BASE.replace(
        b"<erules:title>CS-VLA.305 Strength", b"<erules:title>CS-VLA.306 Strength"
    )
    result = _diff(cache, new)
    (topic,) = [t for t in result["topics"] if t["change"] == "changed"]
    assert topic["match"] == "erules_id"
    assert "renamed" in topic["flags"]
    assert topic["from"]["designation"] == "CS-VLA.305"
    assert topic["to"]["designation"] == "CS-VLA.306"
    # Found from either side's designation.
    assert _diff_again(cache, rule="CS-VLA.305")["topic"]["to"]["designation"] == "CS-VLA.306"
    assert _diff_again(cache, rule="CS-VLA.306")["topic"]["from"]["designation"] == "CS-VLA.305"


def test_designation_pairs_when_erules_id_changes(cache: Path):
    new = BASE.replace(b"<erules:id>CS-VLA.305</erules:id>", b"<erules:id>ERULES-99</erules:id>")
    result = _diff(cache, new, changes=["added", "removed", "changed", "unchanged"])
    assert result["summary"]["added"] == result["summary"]["removed"] == 0
    assert _by_designation(result)["CS-VLA.305"]["match"] == "designation"


def test_only_provenance_lines_changed_is_flagged(cache: Path):
    at = BASE.rindex(b"</erules:topic>")
    new = BASE[:at] + b"<w:p><w:r><w:t>[Amdt VLA/2]</w:t></w:r></w:p>" + BASE[at:]
    topic = _by_designation(_diff(cache, new))["CS-VLA.305"]
    assert topic["flags"] == ["text_changed", "stamps_only"]


def test_same_words_in_other_paragraphs_is_formatting_only(cache: Path):
    new = BASE.replace(
        b"all limit loads unless otherwise specified.</w:t>",
        b"all limit loads</w:t></w:r></w:p><w:p><w:r><w:t>unless otherwise specified.</w:t>",
    )
    topic = _by_designation(_diff(cache, new))["CS-VLA.303"]
    assert topic["flags"] == ["formatting_changed"]
    (op,) = _diff_again(cache, rule="CS-VLA.303")["topic"]["blocks"]
    assert op["formatting_only"] is True


def test_unknown_rule_is_no_match(cache: Path):
    result = _diff(cache, BASE + b"\n", rule="CS-VLA.999")
    assert result["status"] == Status.NO_MATCH.value
    assert result["topic"] is None


def test_same_version_twice_is_an_error(cache: Path):
    _version(cache, "amendment-1", BASE)
    with pytest.raises(ToolError) as info:
        api.diff_regulation("cs-vla", "amendment-1", "amendment-1")
    assert info.value.status is Status.ERROR


def test_missing_version_is_not_cached(cache: Path):
    _version(cache, "amendment-1", BASE)
    with pytest.raises(ToolError) as info:
        api.diff_regulation("cs-vla", "amendment-1", "amendment-9")
    assert info.value.status is Status.NOT_CACHED


def test_unknown_change_kind_is_rejected(cache: Path):
    with pytest.raises(ToolError):
        api.diff_regulation("cs-vla", "amendment-1", "amendment-2", changes=["moved"])


def test_topic_list_pages(cache: Path):
    new = BASE.replace(b"1.5", b"2.0").replace(b"detrimental", b"permanent")
    first = _diff(cache, new, limit=1)
    assert first["page"] == {"offset": 0, "returned": 1, "total": 2, "next_offset": 1}
    second = _diff_again(cache, limit=1, offset=1)
    assert second["page"]["next_offset"] is None
    assert first["topics"][0] != second["topics"][0]


def test_unchanged_on_request(cache: Path):
    result = _diff(cache, BASE.replace(b"1.5", b"2.0"), changes=["unchanged"])
    assert [t["to"]["designation"] for t in result["topics"]] == ["CS-VLA.305"]


def test_cli_json_and_exit_codes(cache: Path):
    _version(cache, "amendment-1", BASE)
    _version(cache, "amendment-2", BASE.replace(b"1.5", b"2.0"))
    runner = CliRunner()
    ok = runner.invoke(app, ["diff", "cs-vla", "--from", "amendment-1", "--to", "amendment-2", "--json"])
    assert ok.exit_code == 0, ok.output
    assert '"text_changed"' in ok.output
    missing = runner.invoke(
        app, ["diff", "cs-vla", "--from", "amendment-9", "--to", "amendment-2", "--json"]
    )
    assert missing.exit_code == 3
    human = runner.invoke(
        app, ["diff", "cs-vla", "--from", "amendment-1", "--to", "amendment-2", "--rule", "CS-VLA.303"]
    )
    assert human.exit_code == 0, human.output
    assert "- A factor of safety of 1.5" in human.output
    assert "+ A factor of safety of 2.0" in human.output


@pytest.mark.parametrize(
    "text",
    ["[Amdt VLA/2]", "[AMC & GM to CS-23: Issue 4] [AMC & GM to CS-23: Issue 5]", "ED Decision 2017/013/R"],
)
def test_stamp_lines(text: str):
    assert is_stamp(text)


@pytest.mark.parametrize("text", ["(a) [reserved]", "See ED Decision 2017/013/R for details", ""])
def test_not_stamp_lines(text: str):
    assert not is_stamp(text)


def test_figures_compare_by_hash():
    old = [{"kind": "figure", "text": "Figure 1", "sha256": "aa"}]
    new = [{"kind": "figure", "text": "Figure 1", "sha256": "bb"}]
    (op,) = block_ops(old, new)
    assert op["op"] == "replaced"
    assert not op.get("formatting_only")


def test_a_file_path_is_rejected():
    with pytest.raises(ToolError, match="not a file path"):
        api.diff_regulation(str(FIXTURE), "amendment-1", "amendment-2")


def test_two_slugs_with_the_same_bytes_are_an_error(cache: Path):
    _version(cache, "amendment-1", BASE)
    _version(cache, "amendment-1-copy", BASE)
    with pytest.raises(ToolError, match="same publication") as info:
        api.diff_regulation("cs-vla", "amendment-1", "amendment-1-copy")
    assert info.value.details["sha256"]


def test_no_latest_pointer_asks_for_to(cache: Path):
    _version(cache, "amendment-1", BASE)
    _version(cache, "amendment-2", BASE.replace(b"1.5", b"2.0"))
    with pytest.raises(ToolError, match="--to") as info:
        api.diff_regulation("cs-vla", "amendment-1")
    assert "amendment-2" in info.value.message


def _topic(designation: str, *, eid: str = "", title: str = "", parents=("Subpart A",), text="x"):
    from easa_erules.diff import _Topic

    return _Topic(
        node=object(),
        ordinal=0,
        id=designation or title,
        designation=designation,
        title=title or designation,
        erules_id=eid,
        parents=tuple(parents),
        blocks=[{"kind": "paragraph", "text": text}],
    )


def test_pairing_order_and_no_text_similarity():
    from easa_erules.diff import _pair

    old = [
        _topic("CS-1", eid="E1"),
        _topic("CS-2", eid="E2"),
        _topic("", title="Annex part 1", parents=("Annex",)),
        _topic("CS-3", eid="E3", text="same words"),
    ]
    new = [
        _topic("CS-1 renumbered", eid="E1"),
        _topic("CS-2", eid="E2-new"),
        _topic("", title="Annex part 1", parents=("Annex",)),
        _topic("CS-4", eid="E4", text="same words"),
    ]
    pairs, removed, added = _pair(old, new)
    how = {o.designation or o.title: (n.designation or n.title, m) for o, n, m in pairs}
    assert how == {
        "CS-1": ("CS-1 renumbered", "erules_id"),
        "CS-2": ("CS-2", "designation"),
        "Annex part 1": ("Annex part 1", "title"),
    }
    # Identical text is not a reason to pair: CS-3 and CS-4 stay apart.
    assert [t.designation for t in removed] == ["CS-3"]
    assert [t.designation for t in added] == ["CS-4"]


def test_ambiguous_keys_do_not_pair():
    from easa_erules.diff import _pair

    old = [_topic("CS-1", eid="E1"), _topic("CS-1", eid="E2")]
    new = [_topic("CS-1", eid="E9"), _topic("CS-1", eid="E8")]
    pairs, removed, added = _pair(old, new)
    assert pairs == [] and len(removed) == len(added) == 2


def test_moved_and_title_flags():
    from easa_erules.diff import _compare

    old = _topic("CS-1", eid="E1", title="CS-1 Old", parents=("Subpart A",))
    new = _topic("CS-1", eid="E1", title="CS-1 New", parents=("Subpart B",))
    entry = _compare(old, new, "erules_id")
    assert entry.change == "changed"
    assert entry.flags == ["title_changed", "moved"]
    assert entry.ops == []


def _parse_bytes(tmp_path: Path, name: str, data: bytes):
    path = tmp_path / name
    path.write_bytes(data)
    return api.parse_source(str(path))[0]


INLINE = Path("tests/fixtures/inline-content.xml").read_bytes()


def test_footnote_wording_is_compared(tmp_path: Path):
    from easa_erules.diff import compare_documents

    old = _parse_bytes(tmp_path, "old.xml", INLINE)
    new = _parse_bytes(tmp_path, "new.xml", INLINE.replace(b"22.8.2018, p. 1.", b"22.8.2018, p. 2."))
    (entry,) = [e for e in compare_documents(old, new) if e.change == "changed"]
    assert entry.new.designation == "CS-TEST.335"
    (op,) = entry.ops
    assert [b["kind"] for b in op["to"]] == ["footnote"]
    assert op["words"] == [{"from": "1.", "to": "2."}]


def test_footnote_renumbering_alone_is_no_change():
    """Markers count through the document: one footnote added earlier
    renumbers every later one (CS-29.865, Amdt 11 → 12)."""
    old = [
        {"kind": "paragraph", "text": "under Directive 89/686/EEC[^10] or 2016/425[^11]"},
        {"kind": "footnote", "text": "[^10] OJ L 399"},
    ]
    new = [
        {"kind": "paragraph", "text": "under Directive 89/686/EEC[^12] or 2016/425[^13]"},
        {"kind": "footnote", "text": "[^12] OJ L 399"},
    ]
    assert block_ops(old, new) == []


def test_title_number():
    from easa_erules.diff import title_number

    assert title_number("21.A.91 Classification of changes") == "21.A.91"
    assert title_number("GM1 21L.A.63 Classification") == "GM1 21L.A.63"
    assert title_number("COMMISSION REGULATION (EU) No 748/2012") == ""
    assert title_number("Appendix A Reports") == ""
    assert title_number("Article 3 Definitions") == ""


def test_section_with_new_title_and_renamed_parent_pairs_by_number():
    from easa_erules.diff import _pair

    old = [_topic("", title="21.A.91 Classification of changes to a type-certificate", parents=("SUBPART D",))]
    new = [_topic("", title="21.A.91 Classification of changes to a type certificate", parents=("SUBPART D NEW",))]
    ((o, n, how),) = _pair(old, new)[0]
    assert how == "title_number"


def test_renamed_parent_pairs_by_title():
    from easa_erules.diff import _pair

    old = [_topic("", title="21.A.307 Eligibility", parents=("Appendices",))]
    new = [_topic("", title="21.A.307 Eligibility", parents=("PART 21 LIGHT",))]
    ((o, n, how),) = _pair(old, new)[0]
    assert how == "title_anywhere"
    old = [_topic("", title="21.A.307 Eligibility", parents=("SUBPART K PARTS",))]
    new = [_topic("", title="21.A.307 Eligibility", parents=("SUBPART K PARTS AND CMU",))]
    ((o, n, how),) = _pair(old, new)[0]
    assert how == "title_in_parent"


def test_ambiguous_rule_names_the_candidates(cache: Path):
    # Two topics printed with the same designation (different ERulesIds).
    start = BASE.rindex(b"<erules:topic>", 0, BASE.index(b"<erules:id>CS-VLA.305"))
    end = BASE.index(b"</erules:topic>", start) + len(b"</erules:topic>")
    twin = BASE[start:end].replace(b"<erules:id>CS-VLA.305", b"<erules:id>ERULES-TWIN")
    doubled = BASE[:end] + twin + BASE[end:]
    _version(cache, "amendment-1", doubled)
    _version(cache, "amendment-2", doubled.replace(b"detrimental", b"permanent"))
    result = api.diff_regulation("cs-vla", "amendment-1", "amendment-2", rule="CS-VLA.305")
    assert "ambiguous_rule" in result["warnings"]
    assert len(result["candidates"]) == 2
    assert {c["to"]["erules_id"] for c in result["candidates"]} == {"CS-VLA.305", "ERULES-TWIN"}


def test_renamed_parent_is_not_a_move():
    from easa_erules.diff import _compare

    old = _topic("21.A.307", eid="E1", parents=("PART 21", "SUBPART K – PARTS AND APPLIANCES"))
    new = _topic("21.A.307", eid="E1", parents=("PART 21", "SUBPART K – PARTS, APPLIANCES, AND CMU COMPONENTS"))
    assert _compare(old, new, "erules_id").flags == []
    higher = _topic("21.A.307", eid="E1", parents=("Incorporated amendments", "SUBPART K – PARTS AND APPLIANCES"))
    assert _compare(higher, old, "erules_id").flags == []
    spaced = _topic("Article 1", eid="E2", parents=("COMMISS ION REGULATION (EU) No 748/2012",))
    joined = _topic("Article 1", eid="E2", parents=("COMMISSION REGULATION (EU) No 748/2012",))
    assert _compare(spaced, joined, "erules_id").flags == []


def test_repeated_designation_pairs_by_title():
    """Part-21 prints dozens of "AMC NO 1"; the title still tells them apart."""
    from easa_erules.diff import _pair

    old = [
        _topic("AMC NO 1", eid="A", title="AMC No 1 to 21.A.3A(a) Collection"),
        _topic("AMC NO 1", eid="B", title="AMC No 1 to 21.A.239(a) Design assurance"),
    ]
    new = [
        _topic("AMC NO 1", eid="X", title="AMC No 1 to 21.A.239(a) Design assurance"),
        _topic("AMC NO 1", eid="Y", title="AMC No 1 to 21.A.3A(a) Collection"),
    ]
    pairs, removed, added = _pair(old, new)
    assert {(o.erules_id, n.erules_id) for o, n, _ in pairs} == {("A", "Y"), ("B", "X")}
    assert not removed and not added


def test_same_title_under_renamed_parents_pairs_by_parent_label():
    from easa_erules.diff import _pair

    text = "Administrative procedures established by the Agency shall apply"
    old = [
        _topic("", title=text, parents=("SUBPART K – PARTS",), text="k"),
        _topic("", title=text, parents=("SUBPART Q – IDENTIFICATION",), text="q"),
    ]
    new = [
        _topic("", title=text, parents=("SUBPART Q – IDENTIFICATION, CMUs",), text="q"),
        _topic("", title=text, parents=("SUBPART K – PARTS, CMU COMPONENTS",), text="k"),
    ]
    pairs, removed, added = _pair(old, new)
    assert {(o.parents[0][:10], n.parents[0][:10], how) for o, n, how in pairs} == {
        ("SUBPART K ", "SUBPART K ", "title_in_parent"),
        ("SUBPART Q ", "SUBPART Q ", "title_in_parent"),
    }
