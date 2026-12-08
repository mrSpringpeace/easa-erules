"""Sections that hold their wording directly are topics of their own.

UAS: the Annex to Regulation (EU) 2019/945 prints the class requirements
("PART 1 — Requirements for a class C0 …") as undesignated sections. Until
0.6.1 search, context and extract could not reach them.
"""

from __future__ import annotations

from pathlib import Path

from easa_erules import api
from easa_erules.api import _content_page
from easa_erules.model import (
    HeadingNode,
    ParagraphNode,
    RegulationDocument,
    RegulationRequirement,
    RegulationSection,
    TextNode,
)
from easa_erules.navigation import build_navigation

FIXTURE = Path("tests/fixtures/cs-vla-sample.xml")


def _para(text: str) -> ParagraphNode:
    para = ParagraphNode()
    para.add_child(TextNode(text=text))
    return para


def _section(title: str, *children: object) -> RegulationSection:
    section = RegulationSection(title=title)
    heading = HeadingNode()
    heading.add_child(TextNode(text=title))
    section.add_child(heading)
    for child in children:
        section.add_child(child)
    return section


def _ids(doc: RegulationDocument) -> list[str]:
    return [node.title for node in build_navigation(doc).navigable]


def test_section_holding_text_is_navigable():
    part = _section("PART 1 — Requirements for a class C0", _para("have an MTOM of less than 250 g"))
    doc = RegulationDocument()
    doc.add_child(part)
    nav = build_navigation(doc)
    assert nav.navigable == [part]
    assert nav.structure_kind_by_id[part.id] == "part"
    assert nav.outline[0]["navigable"] is True


def test_headings_toc_and_front_matter_stay_headings():
    rule = RegulationRequirement(designation="CS-VLA.1", title="Applicability")
    rule.add_child(_para("text"))
    doc = RegulationDocument()
    doc.add_child(_section("SUBPART A", _para("intro"), rule))  # holds a rule
    doc.add_child(_section("Table of contents", _para("CS-VLA.1 Applicability")))
    doc.add_child(_section("Disclaimer", _para("no liability")))
    doc.add_child(_section("List of revisions", _para("Amendment 1")))
    doc.add_child(_section("Empty heading"))
    assert _ids(doc) == ["Applicability"]


def test_extract_by_node_id_and_in_pages():
    first = api.extract_rule(str(FIXTURE), "CS-VLA.303")
    node_id = first["rule"]["id"]
    blocks = first["rule"]["content"]
    assert len(blocks) > 1
    assert "content_page" not in first  # fits: the plain shape

    # The id of a search hit works where there is no designation.
    hits = api.query_regulation(str(FIXTURE), "factor of safety")["hits"]
    by_id = api.extract_rule(str(FIXTURE), hits[0]["id"])
    assert by_id["status"] == "ok"

    page1 = api.extract_rule(str(FIXTURE), "CS-VLA.303", max_chars=1)
    assert page1["rule"]["content"] == blocks[:1]
    assert page1["content_page"] == {"offset": 0, "returned": 1, "total": len(blocks), "next_offset": 1}
    assert "content_truncated" in page1["warnings"]

    rest = api.extract_rule(str(FIXTURE), "CS-VLA.303", content_offset=1)
    assert rest["rule"]["content"] == blocks[1:]
    assert rest["content_page"]["next_offset"] is None
    assert "content_truncated" not in rest["warnings"]
    assert node_id


def test_content_page_always_returns_a_block():
    big = [{"text": "x" * 100}, {"text": "y"}]
    taken, page = _content_page(big, 0, 10)
    assert taken == big[:1] and page["next_offset"] == 1
    assert _content_page(big, 0, None) == (big, {})
    assert _content_page(big, 0, 10_000) == (big, {})
