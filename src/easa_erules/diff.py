"""Deterministic comparison of two versions of one publication.

What changed between Amendment M and N is a question every design office
asks, and the answer has to be as trustworthy as the text itself: nothing
inferred, nothing silently dropped.

How topics are paired, in this order, each step only among the topics still
unpaired and only on keys that are unique on both sides:

1. ERulesId. EASA keeps it across amendments: CS-23 Amdt 5 → 6 pairs 268 of
   269 topics by it, including two AMCs whose designation changed
   (checked 2026-12-08).
2. Designation, for the rare item that got a new ERulesId.
3. Title within the same parent. From here on any topic still unpaired takes
   part, since a designation can repeat (Part-21 prints dozens of "AMC NO 1").
   Then title under the same parent label ("SUBPART K"), for a renamed
   parent.
4. Title alone, for those whose parent was renamed (Part-21, July 2024 →
   November 2025: "SUBPART K – PARTS AND APPLIANCES" gained "… CMU
   COMPONENTS"; 198 sections paired only from here on).
5. The rule number a title opens with ("21.A.91 …"), for a section whose
   title wording changed. Part-21 rules carry no designation (2026-12-08).
6. Title and identical text, for sections whose title repeats elsewhere.

Nothing is paired by text similarity: 6 is exact equality. A topic that matches none of these is
reported as removed and another as added; a wrong pairing would be worse.

Text is compared block by block (heading, paragraph, table row, figure),
whitespace-insensitively. Figures compare by image hash.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from .parser.footnotes import without_footnote_numbers

#: Most word-level changes reported for one replaced block range.
MAX_WORD_CHANGES = 50

# Lines EASA adds to mark where text came from: "[Amdt 23/6]",
# "[AMC & GM to CS-23: Issue 5]", "ED Decision 2023/017/R". A change made only
# of these is flagged, not hidden.
_STAMP = re.compile(
    r"^(?:\[[^\[\]]*\]\s*)+$|^ED\s+Decision\s+\d{4}/\d{3}/[A-Z]$",
    re.IGNORECASE,
)
# The number a title opens with, for sections the parser gives no designation
# (Part-21 November 2025: "21.A.91 Classification of changes …",
# "GM1 21L.A.63 …"). Needs a dotted number, so "COMMISSION REGULATION" or
# "Appendix" never count.
_TITLE_NUMBER = re.compile(
    r"^((?:(?:AMC|GM)\d*(?:bis)?\s+(?:to\s+)?)*\d+[A-Z]?(?:\.[A-Z0-9]+)+(?:\([a-z0-9]+\))*)(?=\s|$)"
)


@dataclass(slots=True)
class _Topic:
    node: Any
    ordinal: int
    id: str
    designation: str
    title: str
    erules_id: str
    parents: tuple[str, ...]
    blocks: list[dict[str, Any]]
    occurrences: int = 1

    def ref(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "designation": self.designation,
            "title": self.title,
            "erules_id": self.erules_id,
        }
        if self.occurrences > 1:
            out["occurrences"] = self.occurrences
        return out


@dataclass(slots=True)
class _Entry:
    change: str
    match: str | None
    old: _Topic | None
    new: _Topic | None
    flags: list[str] = field(default_factory=list)
    ops: list[dict[str, Any]] = field(default_factory=list)

    def summary(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "change": self.change,
            "flags": list(self.flags),
            "match": self.match,
            "from": self.old.ref() if self.old else None,
            "to": self.new.ref() if self.new else None,
        }
        if self.change == "changed":
            out["blocks_changed"] = len(self.ops)
        return out


def _norm_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _norm_designation(value: str) -> str:
    from .util.slugify import normalize_designation

    value = _norm_text(value)
    return (normalize_designation(value) or value).replace(" ", "-").upper()


_PARENT_LABEL = re.compile(
    r"^((?:SUBPART|PART|SECTION|CHAPTER|APPENDIX|ANNEX|BOOK|TITLE)\s+[A-Z0-9]+(?:\.[A-Z0-9]+)*)\b",
    re.IGNORECASE,
)


def parent_key(parents: tuple[str, ...]) -> str:
    """The immediate parent by its label, not its full title.

    A renamed subpart ("SUBPART K – PARTS AND APPLIANCES" → "… AND CMU
    COMPONENTS") holds the same rules; that is not a move. Neither is a
    change higher up: Part-21 October 2022 hangs everything under
    "Incorporated amendments", July 2024 under "PART 21".
    """
    if not parents:
        return ""
    label = _norm_text(parents[-1])
    match = _PARENT_LABEL.match(label)
    if match:
        return " ".join(match.group(1).upper().split())
    # Spaces aside: Part-21 July 2024 prints "COMMISS ION REGULATION", later
    # issues "COMMISSION REGULATION"; the 14 articles under it did not move.
    return title_number(label) or "".join(label.upper().split())


def title_number(title: str) -> str:
    """Leading rule number of a title ("21.A.91"), or ""."""
    match = _TITLE_NUMBER.match(_norm_text(title))
    return match.group(1).upper() if match else ""


def is_stamp(text: str) -> bool:
    """A provenance line ("[Amdt 23/6]", "ED Decision 2017/013/R")."""
    return bool(_STAMP.match(_norm_text(text)))


def topic_blocks(node: Any, assets: Any = None) -> list[dict[str, Any]]:
    """The topic's own content as comparable blocks, nested topics excluded."""
    from .model import (
        FigureNode,
        HeadingNode,
        InlineNode,
        ParagraphNode,
        RegulationSection,
        TableNode,
    )
    from .navigation import TOPIC_TYPES
    from .render.text import plain_text

    blocks: list[dict[str, Any]] = []

    def add(kind: str, text: Any, **extra: Any) -> None:
        text = _norm_text(text)
        if text or extra:
            blocks.append({"kind": kind, "text": text, **extra})

    def cell_text(cell: Any) -> str:
        items = cell if isinstance(cell, list) else [cell]
        return _norm_text(" ".join(plain_text(item) for item in items))

    def walk(current: Any) -> None:
        for child in getattr(current, "children", []) or []:
            if isinstance(child, (RegulationSection, *TOPIC_TYPES)):
                continue
            if isinstance(child, HeadingNode):
                add("heading", plain_text(child))
            elif isinstance(child, ParagraphNode):
                add("paragraph", plain_text(child))
            elif isinstance(child, TableNode):
                add("table_caption", child.caption)
                for row in [*child.headers, *child.rows]:
                    add("table_row", " | ".join(cell_text(cell) for cell in row))
            elif isinstance(child, FigureNode):
                asset = assets.get(child.image_path) if assets is not None else None
                add(
                    "figure",
                    " ".join(filter(None, [child.caption, child.alt_text])),
                    sha256=asset.sha256 if asset is not None else None,
                )
            elif isinstance(child, InlineNode):
                add("paragraph", child.text)
            else:
                walk(child)

    walk(node)
    # Footnote wording, in citation order, after the text that cites it.
    from .render.json import topic_footnotes

    for note in topic_footnotes(node):
        add("footnote", f"{note.get('marker', '')} {note.get('text', '')}")
    return blocks


def _comparable(text: str) -> str:
    """Text as compared: footnote markers without their number.

    Markers count footnotes through the whole document ("[^10]"), so one
    footnote added early renumbers every later one. CS-29 Amdt 11 → 12 showed
    CS-29.865 as changed for exactly that (2026-12-08). The footnote wording
    is compared as a block of its own.
    """
    return without_footnote_numbers(text)


def _block_key(block: dict[str, Any]) -> tuple[Any, ...]:
    return (block["kind"], _comparable(block["text"]), block.get("sha256"))


def _topics(parsed: Any) -> list[_Topic]:
    """Navigable topics in source order, identical repeats collapsed."""
    from .navigation import build_navigation

    index = build_navigation(parsed.document)
    topics: list[_Topic] = []
    seen: dict[tuple[Any, ...], _Topic] = {}
    for ordinal, node in enumerate(index.navigable):
        crumbs = index.breadcrumb_by_id.get(node.id, [])[:-1]
        parents = tuple(
            _norm_text(c.get("designation") or c.get("title")) for c in crumbs
        )
        topic = _Topic(
            node=node,
            ordinal=ordinal,
            id=node.id,
            designation=_norm_text(getattr(node, "designation", "")),
            title=_norm_text(getattr(node, "title", "")),
            erules_id=_norm_text(getattr(node, "erules_id", "")).upper(),
            parents=parents,
            blocks=topic_blocks(node, parsed.assets),
        )
        # The publisher prints an AMC that covers several rules once under
        # each of them, same ERulesId and same body. That is one item.
        identity = (
            topic.erules_id,
            topic.designation,
            topic.title,
            tuple(_block_key(b) for b in topic.blocks),
        )
        if topic.erules_id and identity in seen:
            seen[identity].occurrences += 1
            continue
        seen[identity] = topic
        topics.append(topic)
    return topics


def _pair(
    old: list[_Topic], new: list[_Topic]
) -> tuple[list[tuple[_Topic, _Topic, str]], list[_Topic], list[_Topic]]:
    keys = (
        ("erules_id", lambda t: t.erules_id),
        ("designation", lambda t: _norm_designation(t.designation) if t.designation else ""),
        # From here on every topic still unpaired takes part, designated or
        # not: Part-21 prints dozens of "AMC NO 1", so a designation can be
        # useless as a key while the title ("AMC No 1 to 21.A.3A(a) …") is not.
        ("title", lambda t: (t.parents, t.title.upper()) if t.title else ""),
        # The same, with a renamed parent: Part-21 prints "Administrative
        # procedures established by the Agency shall apply" under both
        # SUBPART K and SUBPART Q, and both subparts were renamed in 2025.
        (
            "title_in_parent",
            lambda t: (parent_key(t.parents), t.title.upper()) if t.title else "",
        ),
        ("title_anywhere", lambda t: t.title.upper()),
        ("title_number", lambda t: title_number(t.title)),
        (
            "title_and_text",
            lambda t: (t.title.upper(), tuple(_block_key(b) for b in t.blocks)) if t.blocks else "",
        ),
    )
    pairs: list[tuple[_Topic, _Topic, str]] = []
    rest_old, rest_new = list(old), list(new)
    for how, key in keys:
        def unique(items: list[_Topic], key: Any = key) -> dict[Any, _Topic]:
            groups: dict[Any, list[_Topic]] = {}
            for item in items:
                k = key(item)
                if k:
                    groups.setdefault(k, []).append(item)
            return {k: v[0] for k, v in groups.items() if len(v) == 1}

        by_old, by_new = unique(rest_old), unique(rest_new)
        matched_old: set[int] = set()
        matched_new: set[int] = set()
        for k, o in by_old.items():
            n = by_new.get(k)
            if n is not None:
                pairs.append((o, n, how))
                matched_old.add(id(o))
                matched_new.add(id(n))
        rest_old = [t for t in rest_old if id(t) not in matched_old]
        rest_new = [t for t in rest_new if id(t) not in matched_new]
    return pairs, rest_old, rest_new


def _word_changes(old: str, new: str) -> tuple[list[dict[str, str]], bool]:
    a, b = old.split(), new.split()
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    changes = [
        {"from": " ".join(a[i1:i2]), "to": " ".join(b[j1:j2])}
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]
    return changes[:MAX_WORD_CHANGES], len(changes) > MAX_WORD_CHANGES


def _joined(blocks: list[dict[str, Any]]) -> str:
    return _comparable(" ".join(b["text"] for b in blocks if b["text"]))


def _hashes(blocks: list[dict[str, Any]]) -> list[Any]:
    return [b.get("sha256") for b in blocks if b["kind"] == "figure"]


def _only_stamps_differ(op: dict[str, Any]) -> bool:
    """True when dropping provenance lines leaves both sides identical."""
    def wording(blocks: list[dict[str, Any]]) -> tuple[str, list[Any]]:
        kept = [b for b in blocks if b["kind"] == "figure" or not is_stamp(b["text"])]
        return _joined(kept), _hashes(kept)

    return wording(op["from"]) == wording(op["to"])


def block_ops(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Changed block ranges between two block lists, in document order."""
    matcher = difflib.SequenceMatcher(
        None, [_block_key(b) for b in old], [_block_key(b) for b in new], autojunk=False
    )
    names = {"replace": "replaced", "delete": "removed", "insert": "added"}
    ops: list[dict[str, Any]] = []
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        op: dict[str, Any] = {
            "op": names[tag],
            "from_index": i1,
            "to_index": j1,
            "from": old[i1:i2],
            "to": new[j1:j2],
        }
        if _joined(op["from"]) == _joined(op["to"]) and _hashes(op["from"]) == _hashes(op["to"]):
            # Same words, split or styled differently (a paragraph that became
            # a heading, one paragraph that became three).
            op["formatting_only"] = True
        elif tag == "replace":
            words, truncated = _word_changes(
                _joined(old[i1:i2]),
                _joined(new[j1:j2]),
            )
            op["words"] = words
            if truncated:
                op["words_truncated"] = True
        ops.append(op)
    return ops


def _compare(old: _Topic, new: _Topic, how: str) -> _Entry:
    flags: list[str] = []
    if _norm_designation(old.designation) != _norm_designation(new.designation):
        flags.append("renamed")
    if old.title != new.title:
        flags.append("title_changed")
    if parent_key(old.parents) != parent_key(new.parents):
        flags.append("moved")
    ops = block_ops(old.blocks, new.blocks)
    wording = [op for op in ops if not op.get("formatting_only")]
    if wording:
        flags.append("text_changed")
        if all(_only_stamps_differ(op) for op in wording):
            flags.append("stamps_only")
    elif ops:
        flags.append("formatting_changed")
    if old.occurrences != new.occurrences:
        flags.append("occurrences_changed")
    return _Entry("changed" if flags else "unchanged", how, old, new, flags, ops)


def compare_documents(old_parsed: Any, new_parsed: Any) -> list[_Entry]:
    """Every topic of both versions as one ordered list of entries."""
    old, new = _topics(old_parsed), _topics(new_parsed)
    pairs, removed, added = _pair(old, new)
    entries: list[tuple[tuple[float, ...], _Entry]] = []
    new_pos: dict[int, int] = {}
    for o, n, how in pairs:
        new_pos[id(o)] = n.ordinal
        entries.append(((n.ordinal, 0, 0), _compare(o, n, how)))
    for n in added:
        entries.append(
            ((n.ordinal, 0, 0), _Entry("added", None, None, n, [], block_ops([], n.blocks)))
        )
    # A removed topic goes after the nearest earlier topic that survived.
    for o in removed:
        anchor = -1
        for prev in reversed(old[: old.index(o)]):
            if id(prev) in new_pos:
                anchor = new_pos[id(prev)]
                break
        entries.append(
            ((anchor, 1, o.ordinal), _Entry("removed", None, o, None, [], block_ops(o.blocks, [])))
        )
    entries.sort(key=lambda item: item[0])
    return [entry for _, entry in entries]


def find_entries(
    entries: list[_Entry], old_nodes: list[Any], new_nodes: list[Any]
) -> list[_Entry]:
    """Entries holding the given nodes (from a designation lookup), in order.

    Usually one. Part-21 prints "GM NO 1" under many rules and UAS has
    several "Article 3": a designation can name more than one topic.
    """
    wanted = {id(n) for n in [*new_nodes, *old_nodes]}
    # A collapsed repeat: the lookup may find a later printing of the item.
    keys = {
        (_norm_text(getattr(n, "erules_id", "")).upper(), _norm_text(getattr(n, "designation", "")))
        for n in [*new_nodes, *old_nodes]
    }
    found: list[_Entry] = []
    for entry in entries:
        for topic in (entry.new, entry.old):
            if topic is None:
                continue
            if id(topic.node) in wanted or (
                topic.erules_id and (topic.erules_id, topic.designation) in keys
            ):
                found.append(entry)
                break
    return found


def summarize(entries: list[_Entry]) -> dict[str, Any]:
    counts = {"added": 0, "removed": 0, "changed": 0, "unchanged": 0}
    flags: dict[str, int] = {}
    for entry in entries:
        counts[entry.change] += 1
        for flag in entry.flags:
            flags[flag] = flags.get(flag, 0) + 1
    return {**counts, "total": len(entries), "flags": dict(sorted(flags.items()))}
