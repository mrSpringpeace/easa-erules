"""Industry standards (ASTM) cited in EASA text.

Everything here comes from the EASA publication itself: where it cites a
standard, in which edition, and the standard's title only where the EASA text
prints it right after the citation. Nothing is read from, or inferred about,
the content of a standard: no sections, no requirements. EASA tables that
name sections of a standard contribute the standard and its edition only.

The command and MCP tool built on this can be switched off with the
environment variable named in :data:`DISABLE_ENV`.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

from .model import (
    AcceptableMeansOfComplianceNode,
    GuidanceNode,
    RegulationDocument,
    RegulationRequirement,
    RegulationSection,
)
from .model.node import (
    BoldNode,
    HeadingNode,
    HyperlinkNode,
    InternalReferenceNode,
    ItalicNode,
    TextNode,
)
from .normalize.refdetect import (
    STANDARD_PREFIX,
    find_designations,
    is_table_of_contents,
    standard_number,
)
from .render.text import plain_text

#: Set to 1/true/yes/on to remove the ``standards`` command and MCP tool.
DISABLE_ENV = "EASA_ERULES_DISABLE_STANDARDS"

#: Relation of a citation to its topic, as the EASA structure shows it.
RELATION_CITED = "cited"
RELATION_AMC_TO_STANDARD = "amc_to_standard"

_EDITION_RE = re.compile(r"-(\d{2}[A-Za-z]?\d*)$")
# "AMC1 to ASTM F2245-12d Sub-chapter 6.2": only the standard is taken.
_TO_STANDARD_RE = re.compile(
    r"\bto\s+(?P<cited>ASTM\s+(?P<num>[A-G]\d{3,5}(?:/[A-G]\d{3,5}M)?(?:-\d{2}[a-z]?\d{0,2})?))(?![\w/])",
    re.IGNORECASE,
)
# The title ASTM gives a document always opens with its type.
_TITLE_RE = re.compile(
    r"^(?:Standard\s+)?(?:Specification|Practice|Guide|Test\s+Methods?|Terminology"
    r"|Classification)\s+(?:for|of)\s+\S",
    re.IGNORECASE,
)


def standards_enabled() -> bool:
    """False when the user switched the feature off."""
    value = os.environ.get(DISABLE_ENV, "").strip().lower()
    return value not in {"1", "true", "yes", "on"}


def standard_edition(designation: str) -> str | None:
    """"ASTM F3061/F3061M-24a" → "24a"; None when the citation names no edition."""
    text = " ".join((designation or "").split())
    if not standard_number(text):
        return None
    match = _EDITION_RE.search(text)
    return match.group(1) if match else None


@dataclass(slots=True)
class StandardCitation:
    """One standard cited in one topic (repeats within the topic are counted)."""

    topic_node_id: str
    topic_designation: str
    material_category: str
    cited_text: str
    designation: str
    number: str
    edition: str | None
    title: str | None
    relation: str
    occurrences: int = 1

    def to_dict(self) -> dict[str, Any]:
        return {
            "topic": {
                "id": self.topic_node_id,
                "designation": self.topic_designation,
                "material_category": self.material_category,
            },
            "cited_text": self.cited_text,
            "designation": self.designation,
            "standard": self.number,
            "edition": self.edition,
            "title": self.title,
            "relation": self.relation,
            "occurrences": self.occurrences,
        }


def material_category(node: Any, document_key: str) -> str:
    if isinstance(node, AcceptableMeansOfComplianceNode):
        return "amc"
    if isinstance(node, GuidanceNode):
        return "gm"
    if isinstance(node, RegulationRequirement):
        return (
            "implementing_rule"
            if document_key in {"part-21", "uas-rules"}
            else "certification_specification"
        )
    return ""


def _title_after(siblings: list[Any], index: int) -> str | None:
    """The standard's title, when the EASA text prints it right after the citation.

    Only a title that fills the rest of its line or table cell counts:
    ``F3173/F3173M-21a Standard Specification for Aircraft Handling
    Characteristics``. Anything followed by more text is prose, not a title.
    """
    rest = siblings[index + 1 :]
    if not rest or not all(isinstance(item, (TextNode, BoldNode, ItalicNode)) for item in rest):
        return None
    raw = "".join(item.text or "" for item in rest).strip()
    if not raw or "\n" in raw:
        return None
    text = " ".join(raw.split())
    if not _TITLE_RE.match(text):
        return None
    return text.rstrip(" .;,")


def _relation(topic: Any, number: str) -> str:
    """``amc_to_standard`` for an AMC/GM that EASA titles "AMC1 to ASTM F2245-12d …"."""
    if not isinstance(topic, (AcceptableMeansOfComplianceNode, GuidanceNode)):
        return RELATION_CITED
    label = " ".join(
        f"{getattr(topic, 'designation', '') or ''} {getattr(topic, 'title', '') or ''}".split()
    ).upper()
    if re.search(rf"\bTO\s+ASTM\s+{re.escape(number)}\b", label):
        return RELATION_AMC_TO_STANDARD
    return RELATION_CITED


def collect_citations(document: RegulationDocument, document_key: str) -> list[StandardCitation]:
    """Every standard citation, attributed to the innermost topic around it.

    Order is document order. One entry per topic and cited designation
    (number with edition); ``occurrences`` counts the citations in the text,
    0 when EASA names the standard only in the topic's designation.
    """
    from .navigation import build_navigation

    topic_ids = {node.id for node in build_navigation(document).navigable}
    found: dict[tuple[str, str], StandardCitation] = {}

    def visit_children(
        node: Any, topic: Any, outer: tuple[list[Any], int] | None = None
    ) -> None:
        children = getattr(node, "children", None) or []
        for index, child in enumerate(children):
            if isinstance(child, InternalReferenceNode):
                if (child.metadata or {}).get("reference_type") == "standard" and topic is not None:
                    # A citation that is the whole text of a hyperlink (CS-23
                    # links each standard): its title follows the link.
                    siblings, at = outer if outer and len(children) == 1 else (children, index)
                    record(child, topic, siblings, at)
                continue
            if isinstance(child, HyperlinkNode):
                visit_children(child, topic, (children, index))
                continue
            walk(child, topic)

    def walk(node: Any, topic: Any) -> None:
        if isinstance(node, RegulationSection) and is_table_of_contents(node):
            return
        if getattr(node, "id", None) in topic_ids:
            topic = node
            heading_citation(node)
        if isinstance(node, HeadingNode) and topic is not None:
            heading_text(node, topic)
            return
        visit_children(node, topic)

    def heading_text(node: HeadingNode, topic: Any) -> None:
        """Standards named in a heading inside the topic (CS-23 table headers).

        Reference detection leaves headings alone, so they are matched here.
        Only the standard is taken; the rest of the heading is not.
        """
        text = " ".join(plain_text(node).split())
        if not text or text == " ".join((getattr(topic, "title", "") or "").split()):
            return
        for _start, _end, designation in find_designations(text, authority="EASA"):
            if not designation.startswith(STANDARD_PREFIX):
                continue
            add(topic, text[_start:_end], designation, None)

    def heading_citation(topic: Any) -> None:
        """EASA names the standard in the designation: "AMC1 to ASTM F2245-12d …"."""
        if not isinstance(topic, (AcceptableMeansOfComplianceNode, GuidanceNode)):
            return
        label = " ".join((getattr(topic, "designation", "") or "").split())
        match = _TO_STANDARD_RE.search(label)
        if not match:
            return
        cited = match.group("cited")
        designation = STANDARD_PREFIX + match.group("num")
        found.setdefault(
            (topic.id, designation.upper()),
            StandardCitation(
                topic_node_id=topic.id,
                topic_designation=label,
                material_category=material_category(topic, document_key),
                cited_text=cited,
                designation=designation,
                number=standard_number(designation),
                edition=standard_edition(designation),
                title=None,
                relation=RELATION_AMC_TO_STANDARD,
                occurrences=0,
            ),
        )

    def record(ref: InternalReferenceNode, topic: Any, siblings: list[Any], index: int) -> None:
        designation = ref.target_designation or ""
        add(topic, ref.text or designation, designation, _title_after(siblings, index))

    def add(topic: Any, cited_text: str, designation: str, title: str | None) -> None:
        number = standard_number(designation)
        if not number or not designation.startswith(STANDARD_PREFIX):
            return
        key = (topic.id, designation.upper())
        if key in found:
            found[key].occurrences += 1
            if found[key].title is None:
                found[key].title = title
            return
        found[key] = StandardCitation(
            topic_node_id=topic.id,
            topic_designation=getattr(topic, "designation", "") or "",
            material_category=material_category(topic, document_key),
            cited_text=" ".join(cited_text.split()),
            designation=designation,
            number=number,
            edition=standard_edition(designation),
            title=title,
            relation=_relation(topic, number),
        )

    walk(document, None)
    return list(found.values())


# --------------------------------------------------------------------------
# Query: the ``standards`` command and MCP tool
# --------------------------------------------------------------------------

#: What a search covers; repeated in every result so a reader cannot take an
#: empty result for "EASA cites no such standard anywhere".
SCOPE_NOTE = (
    "EASA publications in the local cache, latest cached version unless a "
    "version is given. Standards are found by pattern in the text; a "
    "publication that is not cached, or a citation written another way, is "
    "not covered."
)

_COLUMNS = (
    "ordinal, topic_node_id, topic_designation, material_category, cited_text, "
    "designation, number, edition, title, relation, occurrences"
)


def _citation_from_row(row: Any) -> StandardCitation:
    return StandardCitation(
        topic_node_id=row["topic_node_id"],
        topic_designation=row["topic_designation"] or "",
        material_category=row["material_category"] or "",
        cited_text=row["cited_text"],
        designation=row["designation"],
        number=row["number"],
        edition=row["edition"],
        title=row["title"],
        relation=row["relation"],
        occurrences=int(row["occurrences"]),
    )


def _matches(citation: StandardCitation, number: str | None, edition: str | None) -> bool:
    if number and citation.number != number:
        return False
    if edition and (citation.edition or "").lower() != edition.lower():
        return False
    return True


def _indexed_citations(source_path: Any, key: str) -> list[StandardCitation]:
    from .search import ensure_index
    from .search.sqlite import connect

    db_path = ensure_index(source_path, document_key=key)
    conn = connect(db_path)
    try:
        rows = conn.execute(f"SELECT {_COLUMNS} FROM standards_idx ORDER BY ordinal").fetchall()
    finally:
        conn.close()
    return [_citation_from_row(row) for row in rows]


def _summarise(groups: list[tuple[dict[str, Any], list[StandardCitation]]]) -> list[dict[str, Any]]:
    """Per standard: the forms, editions and titles the text uses, and where."""
    summary: dict[str, dict[str, Any]] = {}
    for source, citations in groups:
        for citation in citations:
            entry = summary.setdefault(
                citation.number,
                {
                    "standard": citation.number,
                    "cited_as": [],
                    "editions": [],
                    "titles": [],
                    "documents": [],
                    "topics": 0,
                },
            )
            for name, value in (
                ("cited_as", citation.designation),
                ("editions", citation.edition),
                ("titles", citation.title),
                ("documents", source["regulation_id"]),
            ):
                if value and value not in entry[name]:
                    entry[name].append(value)
            entry["topics"] += 1
    return [summary[key] for key in sorted(summary)]


def find_standards(
    standard: str | None = None,
    *,
    regulation: str | None = None,
    version: str | None = None,
    rule: str | None = None,
    edition: str | None = None,
    limit: int = 200,
    offset: int = 0,
    auto_fetch: bool = False,
    compare: bool = False,
) -> dict[str, Any]:
    """Where EASA cites an industry standard (ASTM), or where the FAA accepts one.

    With ``compare`` the result also carries ``shared``: for every standard in
    it, where the other authority lists the same standard number (see
    :func:`_shared`). Same number only: never an equivalence.
    """
    payload = _find_standards(
        standard, regulation=regulation, version=version, rule=rule, edition=edition,
        limit=limit, offset=offset, auto_fetch=auto_fetch,
    )
    if compare:
        payload["shared"] = _shared(payload, auto_fetch=auto_fetch)
        if payload["shared"].get("warnings"):
            payload["warnings"] = [*payload["warnings"], *payload["shared"]["warnings"]]
    return payload


def _find_standards(
    standard: str | None = None,
    *,
    regulation: str | None = None,
    version: str | None = None,
    rule: str | None = None,
    edition: str | None = None,
    limit: int = 200,
    offset: int = 0,
    auto_fetch: bool = False,
) -> dict[str, Any]:
    """Where EASA text cites an industry standard (ASTM), with edition.

    * ``standard`` alone: every cached EASA publication.
    * ``regulation``: one publication (``version`` optional); without
      ``standard`` it lists every standard that publication cites.
    * ``regulation`` + ``rule``: the standards cited by that rule and by the
      AMC/GM and rules related to it.
    """
    from . import api
    from .contract import Status, ToolError, envelope
    from .sources.provenance import build_provenance
    from .sources.registry import list_sources

    if not standards_enabled():
        raise ToolError(
            Status.ERROR,
            f"The standards index is switched off ({DISABLE_ENV} is set).",
        )

    number: str | None = None
    if standard:
        number = standard_number(standard)
        if not number:
            raise ToolError(
                Status.ERROR,
                f"Not an ASTM designation: {standard!r}. Use e.g. F2245, "
                "ASTM F2245-12d or F3061/F3061M-24a.",
            )
        edition = edition or standard_edition(" ".join(standard.split()))
    if (version or rule) and not regulation:
        raise ToolError(Status.ERROR, "version and rule need a regulation.")
    limit = max(1, int(limit))
    offset = max(0, int(offset))
    query = {"standard": number, "edition": edition, "regulation": regulation,
             "version": version, "rule": rule}

    if regulation and _is_noa(regulation):
        return _noa_standards(regulation, number, edition, rule, version, auto_fetch, query)

    if rule:
        return _rule_standards(regulation or "", rule, number, edition, version,
                               auto_fetch, limit, offset, query)

    docs = (
        [regulation]
        if regulation
        else [s["id"] for s in list_sources() if str(s.get("authority", "")).upper() == "EASA"]
    )
    groups: list[tuple[dict[str, Any], list[StandardCitation]]] = []
    searched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    warnings: list[str] = []
    single_source: dict[str, Any] | None = None

    for doc in docs:
        try:
            path = api.resolve_source_path(
                doc, version=version, auto_fetch=auto_fetch and bool(regulation)
            )
        except ToolError as exc:
            if regulation:
                raise
            skipped.append({"regulation_id": doc, "status": exc.status.value,
                            "reason": exc.message})
            continue
        key = api.document_key(doc, path)
        try:
            citations = _indexed_citations(path, key)
        except Exception as exc:  # parse or index failure of one publication
            if regulation:
                raise ToolError(Status.PARSE_ERROR, f"Source could not be indexed: {exc}",
                                source=doc) from exc
            skipped.append({"regulation_id": doc, "status": Status.PARSE_ERROR.value,
                            "reason": str(exc)})
            continue
        prov = build_provenance(path, document_key=key)
        for warning in prov.warnings:
            if warning not in warnings:
                warnings.append(warning)
        source = prov.to_dict()
        if regulation:
            single_source = source
        hits = [c for c in citations if _matches(c, number, edition)]
        searched.append({
            "regulation_id": source["regulation_id"],
            "amendment": source["amendment"],
            "version_slug": source["version_slug"],
            "citations": len(hits),
        })
        if hits:
            groups.append((source, hits))

    if skipped:
        warnings.append("publications_not_searched")
    total = sum(len(c) for _s, c in groups)
    if total:
        status = Status.OK
    elif searched:
        status = Status.NO_MATCH
    else:
        status = Status.NOT_CACHED

    # Page over the citations in document order, keeping them grouped.
    results: list[dict[str, Any]] = []
    position = 0
    for source, citations in groups:
        page = [
            c.to_dict()
            for i, c in enumerate(citations, start=position)
            if offset <= i < offset + limit
        ]
        position += len(citations)
        if page:
            results.append({"source": source, "citations": page})
    next_offset = offset + limit if offset + limit < total else None

    return envelope(
        status,
        source=single_source,
        warnings=warnings,
        query=query,
        scope=SCOPE_NOTE,
        total=total,
        page={"offset": offset, "limit": limit, "next_offset": next_offset},
        summary=_summarise(groups),
        results=results,
        searched=searched,
        not_searched=skipped,
    )


def _rule_standards(
    regulation: str,
    rule: str,
    number: str | None,
    edition: str | None,
    version: str | None,
    auto_fetch: bool,
    limit: int,
    offset: int,
    query: dict[str, Any],
) -> dict[str, Any]:
    from . import api
    from .contract import Status, envelope
    from .relations import build_relationship_map

    result, path = api.parse_source(regulation, version=version, auto_fetch=auto_fetch)
    prov = api.provenance_for(regulation, path, result.document)
    source = prov.to_dict()
    matches = api.find_rules(result.document, rule)
    if not matches:
        return envelope(
            Status.NO_MATCH, source=source, warnings=prov.warnings, query=query,
            scope=SCOPE_NOTE, total=0, topics=[], summary=[], results=[],
        )

    node = matches[0]
    related = build_relationship_map(result.document, result.references).related_for(node)
    topics = [{"id": n.id, "designation": getattr(n, "designation", "") or "",
               "role": "rule"} for n in matches]
    for role, key in (("requirement", "requirements"), ("amc", "amc"), ("gm", "gm")):
        topics.extend({"id": item["id"], "designation": item["designation"], "role": role}
                      for item in related[key])
    seen_ids: list[str] = []
    for topic in topics:
        if topic["id"] not in seen_ids:
            seen_ids.append(topic["id"])
    topics = [next(t for t in topics if t["id"] == i) for i in seen_ids]

    key = api.document_key(regulation, path)
    citations = [
        c for c in collect_citations(result.document, key)
        if c.topic_node_id in seen_ids and _matches(c, number, edition)
    ]
    total = len(citations)
    page = [c.to_dict() for c in citations[offset : offset + limit]]
    return envelope(
        Status.OK if total else Status.NO_MATCH,
        source=source,
        warnings=prov.warnings,
        query=query,
        scope=SCOPE_NOTE,
        total=total,
        page={"offset": offset, "limit": limit,
              "next_offset": offset + limit if offset + limit < total else None},
        topics=topics,
        summary=_summarise([(source, citations)]),
        results=[{"source": source, "citations": page}] if page else [],
    )


# --------------------------------------------------------------------------
# FAA: standards accepted by a Notification of Availability
# --------------------------------------------------------------------------

#: What an FAA result covers.
NOA_SCOPE_NOTE = (
    "Standards the FAA lists as accepted in this Federal Register document, "
    "per aircraft category and per 14 CFR section, with the FAA's notes, as "
    "printed. Not the content of any standard. A note can add a standard to a "
    "section or take one out: read the notes of every entry."
)


def _is_noa(regulation: str) -> bool:
    from .noa import NOA_TYPE
    from .sources.registry import get_source

    try:
        return get_source(regulation).get("type") == NOA_TYPE
    except KeyError:
        return False


def _section_key(text: str) -> str:
    """"§ 22.110" / "22.110" / "§§ 21.190(c)" → "22.110" / "21.190(c)"."""
    return re.sub(r"[§\s]", "", text or "").lower()


def _noa_standards(
    regulation: str,
    number: str | None,
    edition: str | None,
    rule: str | None,
    version: str | None,
    auto_fetch: bool,
    query: dict[str, Any],
) -> dict[str, Any]:
    from . import api
    from .contract import Status, ToolError, envelope
    from .noa import federal_register_meta, parse_noa

    path = api.resolve_noa_path(regulation, version=version, auto_fetch=auto_fetch)
    prov = api.provenance_for(regulation, path, None)
    try:
        document = parse_noa(path)
    except Exception as exc:
        raise ToolError(Status.PARSE_ERROR, f"Parse error: {exc}", source=str(path)) from exc

    def wanted(standard: Any) -> bool:
        if number and standard.number != number:
            return False
        if edition and standard.edition.lower() != edition.lower():
            return False
        return True

    section = _section_key(rule) if rule else ""
    categories: list[dict[str, Any]] = []
    used_notes: set[str] = set()
    total = 0
    for tables in document.categories:
        sections_of: dict[str, list[str]] = {}
        for entry in tables.regulations:
            for standard in entry.standards:
                sections_of.setdefault(standard.designation, []).append(entry.section)
        standards = []
        regulations = []
        if section:
            for entry in tables.regulations:
                if not _section_key(entry.section).startswith(section):
                    continue
                kept = [s for s in entry.standards if wanted(s)]
                if not kept and (number or not entry.text):
                    continue
                item = entry.to_dict()
                item["standards"] = [s.to_dict() for s in kept]
                regulations.append(item)
                total += len(kept) or 1
                for s in kept:
                    used_notes.update(s.notes)
        else:
            for standard in tables.standards:
                if not wanted(standard):
                    continue
                item = standard.to_dict()
                item["sections"] = sections_of.get(standard.designation, [])
                # A section-specific note sits on the side-by-side entry.
                item["section_notes"] = [
                    {"section": entry.section, "notes": s.notes}
                    for entry in tables.regulations
                    for s in entry.standards
                    if s.designation == standard.designation and s.notes
                ]
                standards.append(item)
                total += 1
                used_notes.update(standard.notes)
                for extra in item["section_notes"]:
                    used_notes.update(extra["notes"])
        if standards or regulations:
            categories.append(
                {
                    "category": tables.category,
                    "integration_standard": tables.integration_standard,
                    "tables": [tables.list_table, tables.side_by_side_table],
                    "standards": standards,
                    "regulations": regulations,
                }
            )

    warnings = list(prov.warnings)
    if document.unread:
        warnings.append("noa_rows_not_read")
    return envelope(
        Status.OK if total else Status.NO_MATCH,
        source=prov.to_dict(),
        warnings=warnings,
        query=query,
        scope=NOA_SCOPE_NOTE,
        federal_register=federal_register_meta(path),
        total=total,
        categories=categories,
        notes={key: text for key, text in document.notes.items() if key in used_notes},
        all_notes=document.notes,
        unread=document.unread,
    )


# --------------------------------------------------------------------------
# EASA <-> FAA: the same standard number on both sides
# --------------------------------------------------------------------------

SHARED_RELATION = "shared standard"

#: What a ``shared`` block means, and what it does not.
SHARED_NOTE = (
    "Both sides list the same standard number. That is all this says: not "
    "that a CS paragraph and a 14 CFR section are equivalent, nor that the "
    "editions are the same. Editions are printed as each source prints them."
)


def _numbers_in(payload: dict[str, Any]) -> list[str]:
    numbers: list[str] = []
    if "categories" in payload:
        for category in payload["categories"]:
            items = list(category["standards"])
            for entry in category["regulations"]:
                items.extend(entry["standards"])
            numbers.extend(item["standard"] for item in items)
    else:
        numbers.extend(item["standard"] for item in payload.get("summary", []))
    return sorted(set(numbers))


def _noa_ids() -> list[str]:
    from .noa import NOA_TYPE
    from .sources.registry import list_sources

    return [s["id"] for s in list_sources() if s.get("type") == NOA_TYPE]


def _faa_side(numbers: list[str], auto_fetch: bool) -> tuple[dict[str, list], list, list]:
    """Per standard number, where each FAA notice lists it."""
    from .contract import ToolError

    found: dict[str, list[dict[str, Any]]] = {n: [] for n in numbers}
    searched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for noa in _noa_ids():
        try:
            listing = _noa_standards(noa, None, None, None, None, auto_fetch, {})
        except ToolError as exc:
            skipped.append({"regulation_id": noa, "status": exc.status.value,
                            "reason": exc.message})
            continue
        fr = listing["federal_register"]
        searched.append({"regulation_id": noa, "amendment": listing["source"]["amendment"],
                         "federal_register": fr})
        for category in listing["categories"]:
            for item in category["standards"]:
                if item["standard"] not in found:
                    continue
                notes = list(item["notes"]) + [
                    n for extra in item["section_notes"] for n in extra["notes"]
                ]
                found[item["standard"]].append({
                    "regulation_id": noa,
                    "federal_register": fr.get("citation"),
                    "category": category["category"],
                    "integration_standard": category["integration_standard"],
                    "designation": item["designation"],
                    "edition": item["edition"],
                    "reapproved": item["reapproved"],
                    "title": item["title"],
                    "sections": item["sections"],
                    "notes": {n: listing["all_notes"][n] for n in notes
                              if n in listing["all_notes"]},
                })
    return found, searched, skipped


def _easa_side(numbers: list[str]) -> tuple[dict[str, list], list, list]:
    """Per standard number, where cached EASA publications cite it."""
    from . import api
    from .contract import ToolError
    from .sources.provenance import build_provenance
    from .sources.registry import list_sources

    found: dict[str, list[dict[str, Any]]] = {n: [] for n in numbers}
    searched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for doc in [s["id"] for s in list_sources() if str(s.get("authority", "")).upper() == "EASA"]:
        try:
            path = api.resolve_source_path(doc)
            key = api.document_key(doc, path)
            citations = _indexed_citations(path, key)
        except ToolError as exc:
            skipped.append({"regulation_id": doc, "status": exc.status.value,
                            "reason": exc.message})
            continue
        except Exception as exc:  # one unreadable publication
            skipped.append({"regulation_id": doc, "status": "parse_error", "reason": str(exc)})
            continue
        source = build_provenance(path, document_key=key).to_dict()
        searched.append({"regulation_id": source["regulation_id"],
                         "amendment": source["amendment"]})
        for citation in citations:
            if citation.number in found:
                found[citation.number].append({
                    "regulation_id": source["regulation_id"],
                    "amendment": source["amendment"],
                    **citation.to_dict(),
                })
    return found, searched, skipped


def _shared(payload: dict[str, Any], *, auto_fetch: bool) -> dict[str, Any]:
    """The other authority's side of every standard in ``payload``.

    An EASA result gets the FAA notices; an FAA result gets every cached EASA
    publication. A standard on one side only is reported as such, and
    nothing is inferred from it.
    """
    numbers = _numbers_in(payload)
    from_faa = "categories" in payload
    if from_faa:
        other, searched, skipped = _easa_side(numbers)
        other_side = "easa"
    else:
        other, searched, skipped = _faa_side(numbers, auto_fetch)
        other_side = "faa"
    warnings = []
    if skipped:
        warnings.append(f"{other_side}_not_searched")
    standards = [{"standard": n, other_side: other[n]} for n in numbers if other[n]]
    return {
        "relation": SHARED_RELATION,
        "note": SHARED_NOTE,
        "other_side": other_side,
        "standards": standards,
        "only_this_side": [n for n in numbers if not other[n]],
        "searched": searched,
        "not_searched": skipped,
        "warnings": warnings,
    }
