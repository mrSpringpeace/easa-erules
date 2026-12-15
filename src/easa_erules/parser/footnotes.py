"""Footnotes (``/word/footnotes.xml``).

The paragraph parser used to skip ``w:footnoteReference``, and nothing read the
footnotes part, so 194 footnotes of the cached publications (188 in the UAS
rules: Official Journal references, definitions of "date of application") were
nowhere in the output. A rule now keeps a marker "[^n]" where the footnote is
cited, and the footnote text travels with the marker (see ``ParagraphParser``)
so ``extract`` can list it next to the rule.
"""

from __future__ import annotations

import re
from typing import Any

from lxml import etree

from ..input.namespaces import W, qname
from ..input.relationships import RelTypes

_SKIP_TYPES = {"separator", "continuationSeparator", "continuationNotice"}

FOOTNOTE_MARKER = re.compile(r"\[\^\d+\]")


def without_footnote_numbers(text: str) -> str:
    """Text with every marker "[^n]" reduced to "[^]".

    Markers count footnotes through the whole document, so the number says
    where a footnote falls, not what the text says: an item printed twice
    cites its footnote under two numbers, and one footnote added early
    renumbers every later one. Compare text through this.
    """
    return FOOTNOTE_MARKER.sub("[^]", text)


def load_footnotes(package: Any, doc_part: Any) -> dict[str, str]:
    """Footnote id → plain text, for every real footnote in the package."""
    part = None
    rels = getattr(doc_part, "relationships", None)
    if rels:
        for rel in rels:
            if getattr(rel, "type", "") == RelTypes.FOOTNOTES:
                part = package.resolve_part(rel.target, getattr(doc_part, "path", ""))
                break
    if part is None:
        part = package.get_part("word/footnotes.xml")
    if part is None:
        return {}

    try:
        root = part.xml()
    except etree.XMLSyntaxError:
        return {}

    notes: dict[str, str] = {}
    for note in root.iter(qname(W, "footnote")):
        if note.get(qname(W, "type")) in _SKIP_TYPES:
            continue
        note_id = note.get(qname(W, "id"))
        if note_id is None:
            continue
        paragraphs = [_text(p) for p in note.iter(qname(W, "p"))]
        notes[note_id] = " ".join(p for p in paragraphs if p)
    return notes


def _is_footnote_mark(run: etree._Element) -> bool:
    style = run.find(f"{qname(W, 'rPr')}/{qname(W, 'rStyle')}")
    return style is not None and style.get(qname(W, "val")) == "FootnoteReference"


def _text(paragraph: etree._Element) -> str:
    from .omml import M, linearize
    from .paragraphs import _symbol_char

    parts: list[str] = []
    skip_math: set[etree._Element] = set()
    for elem in paragraph.iter():
        if not isinstance(elem.tag, str):
            continue
        if any(anc in skip_math for anc in elem.iterancestors()):
            continue
        qn = etree.QName(elem.tag)
        if qn.namespace == M and qn.localname in ("oMath", "oMathPara"):
            parts.append(linearize(elem))
            skip_math.add(elem)
            continue
        if qn.namespace != W:
            continue
        name = qn.localname
        if name in ("del", "moveFrom", "instrText"):
            skip_math.add(elem)  # skip its subtree as well
            continue
        if name == "r" and _is_footnote_mark(elem):
            # The footnote's own number ("1", or w:footnoteRef) at its start.
            skip_math.add(elem)
            continue
        if name == "t":
            parts.append(elem.text or "")
        elif name in ("tab", "ptab"):
            parts.append(" ")
        elif name in ("br", "cr"):
            parts.append(" ")
        elif name == "noBreakHyphen":
            parts.append("-")
        elif name == "sym":
            parts.append(_symbol_char(elem))
    return re.sub(r"\s+", " ", "".join(parts)).strip()
