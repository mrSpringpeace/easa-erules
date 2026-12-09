"""FAA Notifications of Availability (NOA) of accepted consensus standards.

The FAA publishes in the Federal Register which ASTM standards, in which
edition, it accepts as a means of compliance for light-sport category
aircraft, and which sections of 14 CFR (§ 21.190, part 22 subpart B …) each
one serves. This module downloads such a document from the Federal Register
API and reads its tables. It reads only what the FAA prints: standard
designations, editions, titles, the regulation each is listed against, and the
FAA's footnotes. Nothing about the content of a standard.

A document is cached like every other source: ``<cache>/<id>/versions/<FR
document number>/source.xml`` with ``meta.yaml`` beside it.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import yaml
from lxml import etree

from .sources.cache import document_cache_dir, version_cache_dir

#: Catalog ``type`` of a source read by this module.
NOA_TYPE = "accepted-standards"

FR_API = "https://www.federalregister.gov/api/v1/documents/{number}.json"
_FR_HOSTS = ("https://www.federalregister.gov/", "https://www.govinfo.gov/")
_DOC_NUMBER_RE = re.compile(r"^\d{4}-\d{4,6}$")
_FAA_AGENCY = "federal-aviation-administration"

# "F3815-26a", "F2316-12 (2022)", "F3061/F3061M-24a": number, edition and
# the reapproval year ASTM prints in parentheses.
_DESIGNATION_RE = re.compile(
    r"(?<![\w/-])(?P<number>[A-G]\d{3,5})(?:/[A-G]\d{3,5}M)?-(?P<edition>\d{2}[a-z]?\d{0,2})"
    r"(?:\s*\((?P<reapproved>\d{4})\))?"
)
_CATEGORY_RE = re.compile(r"Light-Sport Category\s+(?P<category>.+?)\s+Based on", re.IGNORECASE)
_SECTION_RE = re.compile(r"^(?P<section>§+\s*\d+\.\d+(?:\([a-z0-9]+\))*)\s*(?P<caption>.*)$")


def _text(node: Any) -> str:
    """Element text with footnote markers (``<SU>``) left out, whitespace collapsed."""
    parts: list[str] = []

    def walk(element: Any) -> None:
        if element.tag != "SU" and element.text:
            parts.append(element.text)
        for child in element:
            walk(child)
            if child.tail:
                parts.append(child.tail)

    walk(node)
    return " ".join("".join(parts).split())


def _notes_in(node: Any) -> list[str]:
    return [" ".join("".join(su.itertext()).split()) for su in node.iter("SU")]


@dataclass(slots=True)
class AcceptedStandard:
    """A standard as the NOA prints it: designation, edition, title, notes."""

    designation: str
    number: str
    edition: str
    reapproved: str | None
    title: str
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "designation": self.designation,
            "standard": self.number,
            "edition": self.edition,
            "reapproved": self.reapproved,
            "title": self.title,
            "notes": list(self.notes),
        }


@dataclass(slots=True)
class RegulationEntry:
    """One row group of a side-by-side table: a 14 CFR section and its standards."""

    section: str
    caption: str
    standards: list[AcceptedStandard] = field(default_factory=list)
    #: What the FAA prints instead of a standard ("N/A.", "ASTM has not submitted …").
    text: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "section": self.section,
            "caption": self.caption,
            "standards": [s.to_dict() for s in self.standards],
            "text": self.text,
        }


@dataclass(slots=True)
class CategoryTables:
    """The two tables the NOA prints for one aircraft category."""

    category: str
    integration_standard: str
    list_table: str
    side_by_side_table: str = ""
    standards: list[AcceptedStandard] = field(default_factory=list)
    regulations: list[RegulationEntry] = field(default_factory=list)


@dataclass(slots=True)
class NoaDocument:
    document_number: str
    title: str
    categories: list[CategoryTables] = field(default_factory=list)
    notes: dict[str, str] = field(default_factory=dict)
    #: Tables or rows that could not be read; reported, never dropped in silence.
    unread: list[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Parsing
# --------------------------------------------------------------------------


def _standards_in(text: str, notes: list[str]) -> list[AcceptedStandard]:
    """Split a cell such as "F2746-26a Standard Specification … . F2483-26 …"."""
    matches = list(_DESIGNATION_RE.finditer(text))
    found: list[AcceptedStandard] = []
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
        title = text[match.end() : end].strip().rstrip(".").strip()
        found.append(
            AcceptedStandard(
                designation=" ".join(match.group(0).split()),
                number=match.group("number"),
                edition=match.group("edition"),
                reapproved=match.group("reapproved"),
                title=title,
                notes=list(notes) if index == len(matches) - 1 else [],
            )
        )
    return found


def _header(table: Any) -> str:
    head = table.find("BOXHD")
    return " ".join(_text(cell) for cell in head) if head is not None else ""


def _integration_standard(table: Any) -> str:
    """"ASTM number as identified in F3815-26a" → "F3815-26a"."""
    match = _DESIGNATION_RE.search(_header(table))
    return " ".join(match.group(0).split()) if match else ""


def _read_list_table(table: Any, title: str, doc: NoaDocument) -> CategoryTables | None:
    category = _CATEGORY_RE.search(title)
    integration = _integration_standard(table)
    if not category or not integration:
        doc.unread.append(f"table without category or integration standard: {title}")
        return None
    tables = CategoryTables(
        category=category.group("category"),
        integration_standard=integration,
        list_table=title,
    )
    for row in table.findall("ROW"):
        cells = row.findall("ENT")
        if len(cells) < 2:
            continue
        found = _standards_in(_text(cells[0]), _notes_in(cells[0]))
        if len(found) != 1:
            doc.unread.append(f"{title}: row {_text(row)!r}")
            continue
        standard = found[0]
        standard.title = _text(cells[1]).rstrip(".").strip()
        tables.standards.append(standard)
    return tables


def _read_side_by_side(table: Any, title: str, tables: CategoryTables, doc: NoaDocument) -> None:
    tables.side_by_side_table = title
    current: RegulationEntry | None = None
    for row in table.findall("ROW"):
        cells = row.findall("ENT")
        left = _text(cells[0]) if cells else ""
        right = cells[1] if len(cells) > 1 else None
        if left:
            match = _SECTION_RE.match(left)
            if right is None:
                # A group heading such as "§ 21.190" or "Part 22 Subpart B".
                current = None
                continue
            if not match:
                doc.unread.append(f"{title}: row {_text(row)!r}")
                current = None
                continue
            current = RegulationEntry(
                section=" ".join(match.group("section").split()),
                caption=match.group("caption").strip(),
            )
            tables.regulations.append(current)
        if right is None or current is None:
            continue
        text = _text(right)
        if not text:
            continue
        standards = _standards_in(text, _notes_in(right))
        if standards and _DESIGNATION_RE.match(text):
            current.standards.extend(standards)
        else:
            current.text = f"{current.text} {text}".strip() if current.text else text


def parse_noa(path: str | Path) -> NoaDocument:
    """Read the accepted-standards tables of a Federal Register NOA (GPO XML)."""
    return parse_noa_bytes(Path(path).read_bytes())


def parse_noa_bytes(data: bytes) -> NoaDocument:
    parser = etree.XMLParser(resolve_entities=False, no_network=True)
    root = etree.fromstring(data, parser)
    number = " ".join("".join(root.findtext(".//FRDOC") or "").split())
    match = re.search(r"\d{4}-\d{4,6}", number)
    doc = NoaDocument(
        document_number=match.group(0) if match else "",
        title=_text(root.find(".//SUBJECT")) if root.find(".//SUBJECT") is not None else "",
    )
    for table in root.iter("GPOTABLE"):
        title_node = table.find("TTITLE")
        title = _text(title_node) if title_node is not None else ""
        head = _header(table)
        if re.search(r"\bASTM (?:number|No\.)", head):
            tables = _read_list_table(table, title, doc)
            if tables is not None:
                doc.categories.append(tables)
        elif "Title 14 regulation" in head:
            integration = _integration_standard(table)
            owner = next(
                (c for c in doc.categories if c.integration_standard == integration), None
            )
            if owner is None:
                doc.unread.append(f"side-by-side table without its list table: {title}")
                continue
            _read_side_by_side(table, title, owner, doc)
        else:
            doc.unread.append(f"table not recognised: {title}")
    doc.notes = _footnotes(root)
    return doc


def _footnotes(root: Any) -> dict[str, str]:
    """Table notes and document footnotes, by the number they are marked with.

    Some change what the FAA accepts (a standard added to or removed from a
    section), so every one is kept, verbatim. A document footnote holds one
    paragraph per number; a table note is one block.
    """
    notes: dict[str, str] = {}
    for holder in (*root.iter("TNOTE"), *root.iter("FTNT")):
        blocks = holder.findall("P") or [holder]
        for block in blocks:
            marks = [m for m in _notes_in(block) if m]
            if marks:
                notes.setdefault(marks[0], _text(block))
    return dict(sorted(notes.items(), key=lambda item: int(item[0]) if item[0].isdigit() else 0))


# --------------------------------------------------------------------------
# Download
# --------------------------------------------------------------------------


def _check_url(url: str) -> str:
    if not any(url.startswith(host) for host in _FR_HOSTS):
        raise ValueError(f"Unexpected download location from the Federal Register API: {url}")
    return url


def fetch_noa(
    entry: dict[str, Any],
    *,
    version: str | None = None,
    cache_root: Path | None = None,
) -> Path:
    """Download one NOA (Federal Register document number) into the cache."""
    import httpx

    from .adapters.faa import USER_AGENT

    documents = list((entry.get("federal_register") or {}).get("documents") or [])
    number = version or (documents[-1] if documents else "")
    if not _DOC_NUMBER_RE.match(number or ""):
        raise ValueError(
            f"Versions of {entry['id']} are Federal Register document numbers "
            f"such as 2026-14298, got {number!r}"
        )

    with httpx.Client(
        follow_redirects=True, timeout=120.0, headers={"User-Agent": USER_AGENT}
    ) as client:
        api_url = FR_API.format(number=number)
        response = client.get(api_url)
        response.raise_for_status()
        info = response.json()
        slugs = [a.get("slug") for a in info.get("agencies") or []]
        if _FAA_AGENCY not in slugs:
            raise ValueError(f"Federal Register document {number} is not an FAA document")
        xml_url = _check_url(info.get("full_text_xml_url") or "")
        response = client.get(xml_url)
        response.raise_for_status()
        payload = response.content

    # The tables must be readable before anything is cached.
    if not parse_noa_bytes(payload).categories:
        raise ValueError(f"Federal Register document {number} has no accepted-standards tables")
    vdir = version_cache_dir(entry["id"], number, cache_root)
    vdir.mkdir(parents=True, exist_ok=True)
    source_path = vdir / "source.xml"
    source_path.write_bytes(payload)

    citation = info.get("citation") or ""
    meta = {
        "document": entry["id"],
        "title": entry["title"],
        "authority": "FAA",
        "version": {"label": f"{citation} (FR Doc. {number})".strip(), "slug": number},
        "source": {
            "landing_page": info.get("html_url") or "",
            "download_url": xml_url,
            "api_url": api_url,
            "pdf_url": info.get("pdf_url") or "",
            "filename": f"{number}.xml",
            "format": "xml",
            "federal_register": {
                "document_number": number,
                "citation": citation,
                "title": info.get("title") or "",
                "type": info.get("type") or "",
                "publication_date": info.get("publication_date") or "",
                "effective_on": info.get("effective_on") or "",
                "docket_ids": list(info.get("docket_ids") or []),
            },
        },
        "retrieved_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "integrity": {"sha256": hashlib.sha256(payload).hexdigest(), "size": len(payload)},
    }
    meta_text = yaml.dump(meta, allow_unicode=True, sort_keys=False)
    (vdir / "meta.yaml").write_text(meta_text, encoding="utf-8")

    if version is None:
        root = document_cache_dir(entry["id"], cache_root)
        (root / "source.xml").write_bytes(payload)
        (root / "meta.yaml").write_text(meta_text, encoding="utf-8")
        (root / "latest").write_text(number + "\n", encoding="utf-8")
    return source_path


def federal_register_meta(source_path: Path) -> dict[str, Any]:
    """The Federal Register block of the ``meta.yaml`` beside *source_path*."""
    meta_path = Path(source_path).parent / "meta.yaml"
    if not meta_path.is_file():
        return {}
    meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    return dict((meta.get("source") or {}).get("federal_register") or {})
