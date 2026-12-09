"""Cross-references written as plain text become graph edges."""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import require_sample

from easa_erules.model import (
    HeadingNode,
    InternalReferenceNode,
    ParagraphNode,
    RegulationDocument,
    RegulationRequirement,
    TextNode,
)
from easa_erules.normalize.refdetect import detect_text_references, find_designations
from easa_erules.parsing import parse_any

FIXTURE = Path("tests/fixtures/cs-vla-sample.xml")


def _para(*texts: str) -> ParagraphNode:
    para = ParagraphNode()
    for text in texts:
        para.add_child(TextNode(text=text))
    return para


def _rule(designation: str, *paragraphs: ParagraphNode) -> RegulationRequirement:
    rule = RegulationRequirement()
    rule.designation = designation
    for para in paragraphs:
        rule.add_child(para)
    return rule


def _doc(*children: object) -> RegulationDocument:
    doc = RegulationDocument()
    for child in children:
        doc.add_child(child)
    return doc


def _refs(node: object) -> list[InternalReferenceNode]:
    found: list[InternalReferenceNode] = []

    def walk(n: object) -> None:
        if isinstance(n, InternalReferenceNode):
            found.append(n)
        for child in getattr(n, "children", []) or []:
            walk(child)

    walk(node)
    return found


def test_find_designations_recognises_easa_forms():
    text = "See CS-VLA 303, CS 23.2000, AMC1 CS-23.2010 and AMC VLA 21(c) for detail."
    found = [d for _s, _e, d in find_designations(text)]
    assert found == ["CS-VLA.303", "CS-23.2000", "AMC1 CS-23.2010", "AMC VLA 21(c)"]


def test_detects_reference_in_running_text():
    doc = _doc(_rule("CS-VLA.307", _para("Compliance must be shown with CS-VLA 303 loads.")))
    assert detect_text_references(doc) == 1

    refs = _refs(doc)
    assert len(refs) == 1
    assert refs[0].target_designation == "CS-VLA.303"
    assert refs[0].metadata["detected"] is True


def test_designation_split_across_word_runs_is_still_found():
    """Word splits runs arbitrarily; a reference must survive that."""
    doc = _doc(_rule("CS-VLA.307", _para("as required by ", "CS-VLA ", "303", " above.")))
    assert detect_text_references(doc) == 1
    assert _refs(doc)[0].target_designation == "CS-VLA.303"


def test_text_is_preserved_exactly():
    original = "Compliance with CS-VLA 303 is required."
    rule = _rule("CS-VLA.307", _para(original))
    detect_text_references(_doc(rule))
    assert rule.children[0].get_text() == original


def test_rule_does_not_reference_itself():
    doc = _doc(_rule("CS-VLA.303", _para("CS-VLA 303 Factor of safety")))
    assert detect_text_references(doc) == 0
    assert _refs(doc) == []


def test_undesignated_nested_section_keeps_parent_designation():
    """Otherwise the enclosing rule starts 'referencing' itself through a subsection."""
    from easa_erules.model import RegulationSection

    section = RegulationSection()
    section.add_child(_para("as stated in CS-VLA 303 above"))
    rule = _rule("CS-VLA.303")
    rule.add_child(section)

    assert detect_text_references(_doc(rule)) == 0


def test_headings_are_not_linkified():
    heading = HeadingNode()
    heading.add_child(TextNode(text="CS-VLA 303 Factor of safety"))
    rule = _rule("CS-VLA.307")
    rule.add_child(heading)

    assert detect_text_references(_doc(rule)) == 0


def test_existing_reference_nodes_are_left_alone():
    """A reference marked up in the source must not be wrapped a second time."""
    ref = InternalReferenceNode(text="CS-VLA 303", target_designation="CS-VLA.303")
    para = ParagraphNode()
    para.add_child(TextNode(text="See "))
    para.add_child(ref)
    rule = _rule("CS-VLA.307", para)

    assert detect_text_references(_doc(rule)) == 0
    assert _refs(rule) == [ref]


def test_base_designation_strips_subparagraph_markers():
    """Text cites CS-23.2240(a); only CS-23.2240 is a topic to resolve against."""
    from easa_erules.parser.document import base_designation

    assert base_designation("CS-23.2240(a)") == "CS-23.2240"
    assert base_designation("CS-23.2240(a)(1)") == "CS-23.2240"
    assert base_designation("AMC1 CS-23.2010(b)") == "AMC1 CS-23.2010"
    # Nothing to strip: the caller must not treat this as an alternative lookup
    assert base_designation("CS-23.2240") == ""
    assert base_designation("") == ""


def test_fixture_still_parses_with_detection_enabled():
    result = parse_any(FIXTURE)
    assert result.document is not None
    assert result.source_topic_count > 0


@pytest.mark.real_sample
def test_real_document_produces_resolved_reference_edges():
    """Running text cites CS 23.2240(a); resolution falls back to CS-23.2240."""
    path = require_sample(Path("tests/real_samples/cs-23.xml"))
    result = parse_any(path)
    refs = _refs(result.document)

    assert refs, "expected cross-references in CS-23"
    resolved = [r for r in refs if r.target_id]
    assert resolved, "expected at least some references to resolve to a topic"

    designations = {r.target_designation for r in resolved}
    assert any(d.startswith("CS-23.") for d in designations)


# --- CS-ETSO --------------------------------------------------------------------
# Measured on CS-ETSO Amdt 17 (fetched 2026-11-06): 324 ETSO citations detected,
# 263 resolve. The rest name another revision ("ETSO-C113" vs the catalogued
# "ETSO-C113b") or an ETSO not in this amendment, and stay unresolved on purpose.
# Detection in cs-vla, cs-22, cs-23 (Amdt 5 and 6), cs-lsa, uas-rules: identical.


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("in accordance with ETSO-C6e and ETSO-2C521.", ["ETSO-C6e", "ETSO-2C521"]),
        ("see ETSO-C44c A1, paragraph 3", ["ETSO-C44c A1"]),
        ("(ETSO-C112d)", ["ETSO-C112d"]),
        ("ETSO-C44c A320 installations", ["ETSO-C44c"]),  # not an amendment suffix
        ("ETSO authorisation holders", []),
        ("ETSO-Cxx", []),
    ],
)
def test_etso_citations(text, expected):
    assert [hit[2] for hit in find_designations(text, authority="EASA")] == expected


def test_unamended_citation_resolves_to_the_only_amendment():
    from easa_erules.parser.document import amended_etso_target

    index = {"ETSO-C146E-A1": "c146e-a1", "ETSO-C113B": "c113b", "ETSO-C5F": "c5f"}
    assert amended_etso_target("ETSO-C146E", index) == "c146e-a1"
    # Another revision letter is another ETSO:
    assert amended_etso_target("ETSO-C113", index) is None
    # Already amended, or not an ETSO: nothing to infer.
    assert amended_etso_target("ETSO-C146E-A1", index) is None
    assert amended_etso_target("CS-23.2000", index) is None
    # Two amendments of one ETSO: ambiguous, not guessed.
    index["ETSO-C146E-A2"] = "c146e-a2"
    assert amended_etso_target("ETSO-C146E", index) is None


@pytest.mark.parametrize(
    "text,expected",
    [
        ("shall comply with ASTM F2339-06, ASTM F2538-07a, 14 CFR Part 33",
         ["ASTM F2339-06", "ASTM F2538-07a"]),
        ("revision of ASTM F3264, currently ASTM F3264-24.", ["ASTM F3264", "ASTM F3264-24"]),
        ("ASTM International F2245-12d", ["ASTM F2245-12d"]),
        ("F3061/F3061M-20 Systems and equipment", ["ASTM F3061/F3061M-20"]),
        ("ASTM F44 consensus standards", []),  # a committee, not a standard
        ("ASTM F44 F3264", ["ASTM F3264"]),  # committee, then the standard (CS-23 AMC)
        ("part F2245 without an edition", []),
    ],
)
def test_standard_citations(text: str, expected: list[str]):
    assert [d for _s, _e, d in find_designations(text, authority="EASA")] == expected


def test_uas_citations():
    found = [d for _s, _e, d in find_designations("see UAS.OPEN.020(1) and AMC1 UAS.STS-01.030")]
    assert found == ["UAS.OPEN.020(1)", "AMC1 UAS.STS-01.030"]


def test_standard_reference_is_typed_and_not_broken():
    from easa_erules.model.graph import lookup_refs
    from easa_erules.validation.links import check_internal_references
    from easa_erules.validation.report import ValidationReport

    doc = _doc(
        _rule("CS-LSA.10", _para("comply with ASTM F2245-12d and ASTM F2245-12d again")),
        _rule("CS-LSA.15", _para("ASTM F2245 applies; see also CS-LSA.10")),
    )
    detect_text_references(doc)
    refs = _refs(doc)
    assert [r.metadata.get("reference_type") for r in refs] == ["standard", "standard", "standard", None]

    report = ValidationReport()
    check_internal_references(doc, report)
    assert all(not e["target_designation"].startswith("ASTM") for e in report.unresolved_references)

    # Any edition, one entry per citing topic and edition.
    node = lookup_refs(doc, "astm f2245")
    assert node is not None
    assert [(e.source_designation, e.target_designation) for e in node.referenced_by] == [
        ("CS-LSA.10", "ASTM F2245-12d"),
        ("CS-LSA.15", "ASTM F2245"),
    ]
    assert lookup_refs(doc, "ASTM F9999") is None


def test_table_of_contents_cites_nothing():
    from easa_erules.model import RegulationSection
    from easa_erules.model.graph import lookup_refs

    toc = RegulationSection(title="Table of contents")
    toc.add_child(_para("CS-VLA 303 Factor of safety"))
    field_code = RegulationSection(title=r'TOC \o "1-3" \h \z')
    field_code.add_child(_para("CS-VLA 303 Factor of safety"))
    doc = _doc(toc, field_code, _rule("CS-VLA.303", _para("text")))
    assert detect_text_references(doc) == 0
    assert lookup_refs(doc, "CS-VLA.303").referenced_by == []


def test_citation_resolves_to_amc_with_listed_designation():
    """ "AMC1 UAS.OPEN.020(5)(c)" in the text is the AMC designated by the list."""
    from easa_erules.model import AcceptableMeansOfComplianceNode
    from easa_erules.parser.document import resolve_document_references

    listed = AcceptableMeansOfComplianceNode(
        designation="AMC1 UAS.OPEN.020(5)(c) and (d), UAS.OPEN.030(3)"
    )
    listed.id = "amc-listed"
    deeper = AcceptableMeansOfComplianceNode(designation="AMC1 UAS.OPEN.020(5)(c)(ii)")
    deeper.id = "amc-deeper"
    doc = _doc(
        _rule("GM1 Article 2(16)", _para("see AMC1 UAS.OPEN.020(5)(c) and AMC1 UAS.OPEN.020(5)")),
        listed,
        deeper,
    )
    detect_text_references(doc)
    resolve_document_references(doc)
    targets = {r.target_designation: r.target_id for r in _refs(doc)}
    assert targets["AMC1 UAS.OPEN.020(5)(c)"] == "amc-listed"
    # "(5)" alone continues with "(c)", not with a list separator
    assert targets["AMC1 UAS.OPEN.020(5)"] == ""
