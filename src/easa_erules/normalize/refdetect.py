"""Detect cross-references written as plain text.

Official EAR packages do not mark cross-references up as elements — a rule that
points at another rule simply spells it out in running text ("...as required by
CS-VLA 303..."). Without this pass the reference graph is empty on every real
document, which is worse than useless for an agent: an empty ``refs`` result
looks like a confident "this rule references nothing".

The pass rewrites matching runs of text into ``InternalReferenceNode`` children
so ``refs``, the validation report and the search index all see them. Nodes
created here carry ``metadata["detected"] = True`` so renderers can tell them
apart from references that were explicit in the source.
"""

from __future__ import annotations

import re
from typing import Any

from ..model import (
    AcceptableMeansOfComplianceNode,
    GuidanceNode,
    HeadingNode,
    InternalReferenceNode,
    RegulationRequirement,
    RegulationSection,
    TableNode,
    TextNode,
)
from ..util.slugify import normalize_designation

_TOPIC_TYPES = (
    RegulationRequirement,
    GuidanceNode,
    AcceptableMeansOfComplianceNode,
    RegulationSection,
)

# Ordered most specific first; case-sensitive on purpose — regulatory text
# writes designations in upper case, and matching "cs" loosely produces noise.
_SUB = r"(?:\([a-z0-9]+\))*"
_EASA_REF_RE = re.compile(
    r"(?<![\w./-])"
    r"(?:"
    rf"(?:AMC|GM)\d*\s+CS[-\s]?[A-Z]{{2,12}}[.\s]\d+{_SUB}"
    rf"|(?:AMC|GM)\d*\s+CS[-\s]?\d+\.\d+{_SUB}"
    rf"|(?:AMC|GM)\d*\s+[A-Z]{{2,12}}\s+\d+{_SUB}"
    rf"|CS[-\s][A-Z]{{2,12}}[.\s]\d+{_SUB}"
    rf"|CS[-\s]\d+\.\d+{_SUB}"
    # ETSO numbers as CS-ETSO cites them: "ETSO-C6e", "ETSO-2C521",
    # "ETSO-C44c A1" (A1 = first amendment). Only the regular form
    # (optional digits, C, digits, optional lowercase letter). The irregular
    # numbers of Amdt 17 ("ETSO-72c" 4x, "ETSO-C2C512" 3x in the source,
    # titles included) are not detected: matching them would need a pattern
    # loose enough to catch prose.
    r"|ETSO-\d*C\d+[a-z]?(?:\s+A\d{1,2}(?!\w))?(?![\w-])"
    # Drone rules: "UAS.OPEN.020(1)", "UAS.STS-01.030". Not "Article 11":
    # running text cites the articles of many regulations that way.
    rf"|(?:(?:AMC|GM)\d*\s+)?UAS\.[A-Z]+(?:-\d+)?\.\d+{_SUB}"
    r")"
)

# Industry standards, as CS-LSA and CS-23 cite them: "ASTM F2245-12d",
# "ASTM F3264", "ASTM F3173/F3173M-15". Committee names ("ASTM F44") have
# fewer than three digits and are not standards. Without the "ASTM" prefix
# only the dated form counts ("F3061/F3061M-20" in the CS-23 tables): a bare
# "F2245" is too close to part numbers and figure labels.
_ASTM_NUMBER = r"[A-G]\d{3,5}(?:/[A-G]\d{3,5}M)?"
_ASTM_EDITION = r"-\d{2}[a-z]?(?:\d{1,2})?"
_STANDARD_RE = re.compile(
    r"(?<![\w/-])"
    # "ASTM F44 F3264": the AMC tables of CS-23 put the committee first.
    rf"(?:ASTM\s+(?:International\s+)?(?:F\d{{2}}\s+)?(?P<num>{_ASTM_NUMBER}(?:{_ASTM_EDITION})?)"
    rf"|(?P<dated>F\d{{4}}(?:/F\d{{4}}M)?{_ASTM_EDITION}))"
    r"(?![\w/])"
)

#: Prefix of every standard designation produced here; see standard_number().
STANDARD_PREFIX = "ASTM "


def standard_number(designation: str) -> str:
    """"ASTM F2245-12d" → "F2245"; "" when it is not a standard citation."""
    text = " ".join((designation or "").split()).upper()
    text = text.removeprefix("ASTM ").removeprefix("INTERNATIONAL ")
    match = re.match(r"([A-G]\d{3,5})(?:/[A-G]\d{3,5}M)?(?:-\d{2}[A-Z]?\d*)?$", text)
    return match.group(1) if match else ""


def _find_standards(text: str) -> list[tuple[int, int, str]]:
    hits: list[tuple[int, int, str]] = []
    for match in _STANDARD_RE.finditer(text):
        number = match.group("num") or match.group("dated")
        hits.append((match.start(), match.end(), STANDARD_PREFIX + number))
    return hits

# 14 CFR citations: "§ 25.1309", "§§ 25.1309, 25.1322", "14 CFR 25.1309",
# "part 25". The section sign may be doubled for a list, and eCFR writes a
# non-breaking space after it.
_FAA_REF_RE = re.compile(
    r"(?<![\w./-])"
    r"(?:"
    rf"(?:14\s+CFR\s+)?§{{1,2}}\s*(?P<num>\d+\.\d+[a-z]?){_SUB}"
    rf"|14\s+CFR\s+(?P<num2>\d+\.\d+[a-z]?){_SUB}"
    r")"
)

# Continuation of a "§§ 25.1309, 25.1322 and 25.1353" list: bare section
# numbers only count when they follow a citation on the same line.
_FAA_LIST_RE = re.compile(rf"(?<![\w./-])(?P<num>\d+\.\d+[a-z]?){_SUB}(?![\w.])")


def _find_easa(text: str) -> list[tuple[int, int, str]]:
    hits: list[tuple[int, int, str]] = []
    for match in _EASA_REF_RE.finditer(text):
        canonical = normalize_designation(match.group(0))
        if canonical:
            hits.append((match.start(), match.end(), canonical))
    return hits


def _find_faa(text: str) -> list[tuple[int, int, str]]:
    """14 CFR citations, including the tail of a ``§§ a, b and c`` list."""
    hits: list[tuple[int, int, str]] = []
    for match in _FAA_REF_RE.finditer(text):
        number = match.group("num") or match.group("num2")
        if not number:
            continue
        suffix = match.group(0)[match.group(0).index(number) + len(number) :]
        hits.append((match.start(), match.end(), f"14 CFR {number}{suffix}"))

        # "§§ 25.1309, 25.1322 and 25.1353" — pick up the bare numbers that
        # follow, but only while the text keeps looking like a citation list.
        if not match.group(0).startswith(("§§", "14")) and "§§" not in text[: match.start() + 2]:
            continue
        cursor = match.end()
        while True:
            joiner = re.match(r"\s*(?:,|and|or|,\s*and|,\s*or)\s*", text[cursor:])
            if not joiner:
                break
            follow = _FAA_LIST_RE.match(text, cursor + joiner.end())
            if not follow:
                break
            number = follow.group("num")
            hits.append((follow.start(), follow.end(), f"14 CFR {follow.group(0)}"))
            cursor = follow.end()
    return hits


def find_designations(text: str, *, authority: str = "") -> list[tuple[int, int, str]]:
    """Return ``(start, end, canonical_designation)`` for every match in *text*.

    Both citation styles are recognised. *authority* restricts detection to one
    of them when the document's origin is known ("EASA" or "FAA"); documents do
    cite across authorities, so the default looks for both.
    """
    key = (authority or "").upper()
    hits: list[tuple[int, int, str]] = []
    if key != "FAA":
        hits.extend(_find_easa(text))
    if key != "EASA":
        hits.extend(_find_faa(text))
    hits.extend(_find_standards(text))

    # Drop overlaps, keeping the earliest and longest match
    hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
    kept: list[tuple[int, int, str]] = []
    for hit in hits:
        if kept and hit[0] < kept[-1][1]:
            continue
        kept.append(hit)
    return kept


_TOC_TITLE = re.compile(r"^(?:TOC\s|Table of contents\b)", re.IGNORECASE)


def is_table_of_contents(node: Any) -> bool:
    r"""The section holding the document's table of contents.

    Word exports title it "Table of contents" or with the raw field code
    ``TOC \o "1-3" \h …``.
    """
    return bool(_TOC_TITLE.match(" ".join(str(getattr(node, "title", "") or "").split())))


def detect_text_references(root: Any, *, authority: str = "") -> int:
    """Rewrite plain-text designations into reference nodes. Returns match count."""
    found = 0

    def split_run(text: str, own: str, out: list[Any]) -> bool:
        """Append text/reference nodes for *text* to *out*. True if any ref found."""
        nonlocal found
        hits = [h for h in find_designations(text, authority=authority) if h[2] != own]
        if not hits:
            if text:
                out.append(TextNode(text=text))
            return False

        cursor = 0
        for start, end, designation in hits:
            if start > cursor:
                out.append(TextNode(text=text[cursor:start]))
            ref = InternalReferenceNode(
                text=text[start:end],
                target_designation=designation,
            )
            ref.metadata["detected"] = True
            if designation.startswith(STANDARD_PREFIX):
                # Not a topic of this document: never "resolved", and not a
                # broken link either.
                ref.metadata["reference_type"] = "standard"
            out.append(ref)
            found += 1
            cursor = end
        if cursor < len(text):
            out.append(TextNode(text=text[cursor:]))
        return True

    def split_inline(container: Any, own: str) -> None:
        children = getattr(container, "children", None)
        if not children:
            return

        rebuilt: list[Any] = []
        changed = False
        # Word splits a single designation across several runs ("CS-VLA " + "303"),
        # so consecutive plain-text children are joined before matching. They carry
        # no formatting of their own, which makes the merge lossless.
        buffer: list[str] = []

        def flush() -> None:
            nonlocal changed
            if not buffer:
                return
            if split_run("".join(buffer), own, rebuilt):
                changed = True
            buffer.clear()

        for child in children:
            # A text node with metadata (footnote marker, equation) is not
            # plain text: merging it would drop the metadata with it.
            if isinstance(child, TextNode) and not child.metadata:
                buffer.append(child.text or "")
                continue
            flush()
            # Nested inline containers (bold, italic, …) are reached by walk()
            rebuilt.append(child)
        flush()

        if changed:
            for node in rebuilt:
                node.parent = container
            container.children = rebuilt

    def walk(node: Any, own: str) -> None:
        if isinstance(node, RegulationSection) and is_table_of_contents(node):
            # Every heading of the document is listed there; none of it is a
            # citation. (Before 0.6.0 the TOC "cited" every rule it listed.)
            return
        if isinstance(node, _TOPIC_TYPES):
            # Undesignated nested sections must not wipe the enclosing rule's
            # designation, or the rule starts "referencing" itself.
            own = normalize_designation(getattr(node, "designation", "") or "") or own

        # Headings are the rule's own label, not a reference to anything.
        # References already marked up in the source stay as they are.
        if isinstance(node, (HeadingNode, InternalReferenceNode)):
            return

        if isinstance(node, TableNode):
            for row in node.headers + node.rows:
                for cell in row:
                    items = cell if isinstance(cell, list) else [cell]
                    for item in items:
                        walk(item, own)

        split_inline(node, own)

        for child in list(getattr(node, "children", []) or []):
            walk(child, own)

    walk(root, "")
    return found
