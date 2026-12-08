"""EASA document parser - main entry point."""

import re
from dataclasses import dataclass
from typing import Any

from lxml import etree

from ..input.package import OpcPackage
from ..model import (
    AssetCollection,
    ReferenceIndex,
    RegulationDocument,
)
from .figures import FigureParser
from .hyperlinks import HyperlinkParser
from .lists import ListParser
from .metadata import MetadataParser
from .paragraphs import ParagraphParser
from .tables import TableParser
from .topics import TopicParser

#: Trailing sub-paragraph markers on a citation, e.g. ``(a)(1)`` in ``CS-23.2240(a)(1)``.
_SUBPARAGRAPH_SUFFIX = re.compile(r"(\([a-z0-9]+\))+$", re.IGNORECASE)

_APPENDIX_HEAD = re.compile(r"^Appendix\s+([A-Z])$")
_APPENDIX_ITEM = re.compile(r"^([A-Z])\d{1,2}(?=\s|$)")


def designate_appendix_items(document: Any) -> int:
    """Give "A1 General" inside "Appendix A" the designation "A1".

    CS-VLA numbers the paragraphs of appendices A, B and F this way. The title
    alone is not enough ("B1 …" could be anything, e.g. a Part-66 licence
    category), so only a topic that follows its own appendix, in document
    order, is designated. Any other designated topic ends the appendix.
    Returns how many topics were designated.
    """
    letter = ""
    count = 0

    def walk(node: Any) -> None:
        nonlocal letter, count
        designation = getattr(node, "designation", None)
        if designation is not None:
            head = _APPENDIX_HEAD.match(designation)
            item = _APPENDIX_ITEM.match(" ".join(str(getattr(node, "title", "") or "").split()))
            if head:
                letter = head.group(1)
            elif designation:
                letter = ""
            elif item and letter and item.group(1) == letter:
                node.designation = item.group(0)
                if not getattr(node, "erules_id", "") and hasattr(node, "erules_id"):
                    node.erules_id = item.group(0)
                count += 1
        for child in getattr(node, "children", []) or []:
            walk(child)

    walk(document)
    return count


def resolve_document_references(document: Any, references: Any = None) -> None:
    """Link internal references to the topics they name, in place.

    Shared by both authorities: the EASA parser and the FAA adapter build the
    same AST, so they resolve it the same way.
    """
    from ..model import InternalReferenceNode

    by_designation: dict[str, Any] = {}

    def index(node: Any) -> None:
        for attr in ("designation", "erules_id"):
            value = getattr(node, attr, "")
            if value:
                by_designation.setdefault(value, node)
        for child in getattr(node, "children", []) or []:
            index(child)

    index(document)

    def normalize(designation: str) -> str:
        return designation.replace(" ", "-").upper()

    norm_index = {normalize(k): v for k, v in by_designation.items()}

    def find_target(designation: str) -> Any | None:
        node = by_designation.get(designation) or norm_index.get(normalize(designation))
        if node is not None:
            return node
        listed = listed_target(normalize(designation), norm_index)
        if listed is not None:
            return listed
        base = base_designation(designation)
        if base:
            node = by_designation.get(base) or norm_index.get(normalize(base))
            if node is not None:
                return node
        return amended_etso_target(normalize(designation), norm_index)

    if references is not None:
        for ref in references.by_designation.values():
            if ref.target_designation and not ref.resolved:
                target = find_target(ref.target_designation)
                if target:
                    ref.target_id = target.id
                    ref.resolved = True
                    if ref.target_id:
                        references.by_target.setdefault(ref.target_id, []).append(ref)

    def walk(node: Any) -> None:
        if isinstance(node, InternalReferenceNode) and node.target_designation:
            target = find_target(node.target_designation)
            if target:
                node.target_id = target.id
        for child in getattr(node, "children", []) or []:
            walk(child)

    walk(document)


_ETSO_AMENDMENT_KEY = re.compile(r"-A\d{1,2}$")


def amended_etso_target(normalized: str, norm_index: dict[str, Any]) -> Any | None:
    """The amended ETSO a citation of its unamended number means, if exactly one.

    CS-ETSO cites "ETSO-C146e" while the document holds only "ETSO-C146e A1",
    the same ETSO with its first amendment (Amdt 17, 2026-11-06: 12 such
    citations of C146e, 10 of C145e). *normalized* and the index keys use the
    "upper case, spaces as hyphens" form. Exactly one "<number>-A<n>" key must
    exist; a different revision letter ("ETSO-C113" vs "ETSO-C113b") is a
    different ETSO and is never matched.
    """
    if not normalized.startswith("ETSO-") or _ETSO_AMENDMENT_KEY.search(normalized):
        return None
    candidates = [
        node
        for key, node in norm_index.items()
        if key.startswith(normalized + "-A") and _ETSO_AMENDMENT_KEY.fullmatch(key[len(normalized):])
    ]
    return candidates[0] if len(candidates) == 1 else None


def listed_target(normalized: str, norm_index: dict[str, Any]) -> Any | None:
    """The AMC/GM whose designation lists the cited one first, if exactly one.

    The UAS rules designate an AMC covering several rules by the whole list,
    "AMC1 UAS.OPEN.020(5)(c) and (d), UAS.OPEN.030(3) …", while the text cites
    "AMC1 UAS.OPEN.020(5)(c)". A key matches when it continues the citation
    with a list separator, not with a deeper sub-paragraph "(ii)". Keys use the
    "upper case, spaces as hyphens" form.
    """
    candidates = {
        id(node): node
        for key, node in norm_index.items()
        if key.startswith(normalized) and key[len(normalized):].startswith((",", "&", "-AND-"))
    }
    return next(iter(candidates.values())) if len(candidates) == 1 else None


def base_designation(designation: str) -> str:
    """Strip sub-paragraph markers from a citation.

    ``CS-23.2240(a)`` → ``CS-23.2240``. Running text cites sub-paragraphs, but
    only the rule itself is a topic, so resolution needs the base form.
    Returns an empty string when there is nothing to strip.
    """
    stripped = _SUBPARAGRAPH_SUFFIX.sub("", designation or "").strip()
    return stripped if stripped and stripped != designation else ""


@dataclass
class ParseResult:
    """Result of parsing an EASA document."""
    document: RegulationDocument
    assets: AssetCollection
    references: ReferenceIndex
    warnings: list[dict[str, Any]]
    unknown_elements: list[dict[str, Any]]
    source_topic_count: int = 0


class EasaDocumentParser:
    """Main parser for EASA eRules documents."""

    def __init__(self, package: OpcPackage):
        self.package = package
        self.doc_part = package.get_main_document_part()
        self.styles_part = package.get_styles_part()
        self.numbering_part = package.get_numbering_part()

        # Sub-parsers
        self.metadata_parser = MetadataParser(self)
        self.topic_parser = TopicParser(self)
        self.paragraph_parser = ParagraphParser(self)
        self.table_parser = TableParser(self)
        self.figure_parser = FigureParser(self)
        self.hyperlink_parser = HyperlinkParser(self)
        self.list_parser = ListParser(self)

        # State
        self.document: RegulationDocument | None = None
        self.assets = AssetCollection()
        self.references = ReferenceIndex()
        self.warnings: list[dict[str, Any]] = []
        self.unknown_elements: list[dict[str, Any]] = []
        self.source_topic_count = 0
        self._element_handlers: dict[str, callable] = {}

        # Footnote id → text, and the number Word prints for each, assigned in
        # order of first citation as Word does.
        from .footnotes import load_footnotes

        self.footnotes: dict[str, str] = (
            load_footnotes(package, self.doc_part) if self.doc_part else {}
        )
        self._footnote_numbers: dict[str, int] = {}

    def footnote_number(self, note_id: str) -> int:
        """The printed number of a footnote (1, 2, …), by first citation."""
        if note_id not in self._footnote_numbers:
            self._footnote_numbers[note_id] = len(self._footnote_numbers) + 1
        return self._footnote_numbers[note_id]

    def parse(self) -> ParseResult:
        """Parse the entire document into a RegulationDocument AST."""
        if not self.doc_part:
            raise ValueError("No main document part found in package")

        # Create root document
        self.document = RegulationDocument()
        self.document.metadata = {}

        # Parse numbering definitions for list formatting
        self.list_parser.parse_numbering_definitions()

        root_xml = self.doc_part.xml()

        # Count source topics before parse (content-loss baseline)
        from ..input.namespaces import ERULES, ERULES_EXPORT, W
        topic_elems = root_xml.findall(f".//{{{ERULES}}}topic")
        topic_elems += root_xml.findall(f".//{{{ERULES_EXPORT}}}topic")
        # Real EAR packages: topics/headings as Word SDT alias/tag values
        sdt_topics = 0
        for sdt in root_xml.findall(f".//{{{W}}}sdt"):
            if self._sdt_kind(sdt) in ("topic", "heading"):
                sdt_topics += 1
        self.source_topic_count = len(topic_elems) + sdt_topics

        # Parse document metadata first
        self.metadata_parser.parse(root_xml)

        # Parse document body
        body = root_xml.find(f".//{{{W}}}body")
        if body is not None:
            self._parse_body(body)
        designate_appendix_items(self.document)

        # Deterministic IDs before reference resolution (refs link by id)
        from ..util.ids import assign_deterministic_ids
        assign_deterministic_ids(self.document)

        # Normalize AST (whitespace, headings, list numbers, ref designations)
        from ..normalize import normalize_document
        normalize_document(self.document)

        # Post-process: resolve references and update inline nodes
        self._resolve_references()

        return ParseResult(
            document=self.document,
            assets=self.assets,
            references=self.references,
            warnings=self.warnings,
            unknown_elements=self.unknown_elements,
            source_topic_count=self.source_topic_count,
        )

    def _parse_body(self, body: etree._Element) -> None:
        """Parse the document body element by element."""
        for child in body:
            self._parse_element(child, self.document)

    def _parse_element(self, elem: etree._Element, parent: Any) -> None:
        """Dispatch element to appropriate parser."""
        from ..input.namespaces import ERULES_NAMESPACES, W

        if not isinstance(elem.tag, str):
            return

        tag = etree.QName(elem.tag).localname
        ns = etree.QName(elem.tag).namespace or ""

        # Handle EASA custom elements (fixture + official export namespaces)
        if ns in ERULES_NAMESPACES:
            self._parse_erules_element(elem, parent)
            return

        # Real EAR packages: structured document tags for topics/headings
        if tag == "sdt" and ns == W:
            self._parse_sdt(elem, parent)
            return

        # Standard WordprocessingML elements
        handler = self._element_handlers.get(tag)
        if handler:
            handler(elem, parent)
        else:
            if tag == "p":
                self.paragraph_parser.parse(elem, parent)
            elif tag == "tbl":
                self.table_parser.parse(elem, parent)
            elif tag in ("sectPr", "bookmarkStart", "bookmarkEnd", "proofErr"):
                return  # structural noise
            else:
                self._add_warning(f"Unhandled element: {tag}", elem)

    def _sdt_kind(self, sdt: etree._Element) -> str | None:
        """Return 'topic' / 'heading' / other from SDT alias or tag."""
        from ..input.namespaces import W, qname

        for local in ("alias", "tag"):
            el = sdt.find(f".//{qname(W, local)}")
            if el is not None:
                val = (el.get(qname(W, "val")) or "").strip().lower()
                if val in ("topic", "heading"):
                    return val
        return None

    def _parse_sdt(self, elem: etree._Element, parent: Any) -> None:
        """Parse a Word structured document tag (real EASA EAR packaging)."""
        from ..input.namespaces import W, qname

        kind = self._sdt_kind(elem)
        content = elem.find(qname(W, "sdtContent"))
        if content is None:
            content = elem.find(f".//{qname(W, 'sdtContent')}")

        if kind == "topic":
            self.topic_parser.parse_sdt(elem, content, parent)
            return
        if kind == "heading":
            # Treat structural headings as section-like nodes from first para
            if content is not None:
                self.topic_parser.parse_sdt_heading(content, parent)
            return

        # Unknown SDT — still parse content so text is not lost
        if content is not None:
            for child in content:
                self._parse_element(child, parent)

    def _parse_erules_element(self, elem: etree._Element, parent: Any) -> None:
        """Parse EASA custom XML elements."""
        local = etree.QName(elem.tag).localname

        if local == "topic":
            self.topic_parser.parse(elem, parent)
        elif local == "metadata":
            # Already parsed at document level, but could be nested
            self.metadata_parser.parse_nested(elem, parent)
        else:
            self._add_unknown_element(f"Unknown EASA element: {local}", elem)

    def _add_warning(self, message: str, elem: etree._Element | None = None) -> None:
        warning = {"message": message}
        if elem is not None:
            warning["element"] = etree.QName(elem.tag).localname
            warning["xpath"] = self._get_xpath(elem)
        self.warnings.append(warning)

    def _add_unknown_element(self, message: str, elem: etree._Element | None = None) -> None:
        warning = {"message": message}
        if elem is not None:
            warning["element"] = etree.QName(elem.tag).localname
            warning["xpath"] = self._get_xpath(elem)
        self.unknown_elements.append(warning)

    def _get_xpath(self, elem: etree._Element) -> str:
        """Generate XPath-like path for debugging."""
        parts = []
        while elem is not None and elem.tag != etree.Comment:
            tag = etree.QName(elem.tag).localname
            parts.append(tag)
            elem = elem.getparent()
        return "/".join(reversed(parts))

    def _resolve_references(self) -> None:
        """Resolve internal references after parsing."""
        from ..model import InternalReferenceNode

        # Build designation -> node index
        by_designation: dict[str, Any] = {}
        self._index_designations(self.document, by_designation)

        def normalize(des: str) -> str:
            return des.replace(" ", "-").upper()

        norm_index = {normalize(k): v for k, v in by_designation.items()}

        def find_target(designation: str) -> Any | None:
            """Exact match, else fall back to the parent rule of a sub-paragraph.

            Running text cites ``CS-23.2240(a)``; only ``CS-23.2240`` is a topic.
            Resolving to the parent keeps the sub-paragraph in the designation
            while still producing a usable edge.
            """
            node = by_designation.get(designation) or norm_index.get(normalize(designation))
            if node is not None:
                return node
            listed = listed_target(normalize(designation), norm_index)
            if listed is not None:
                return listed
            base = base_designation(designation)
            if base:
                node = by_designation.get(base) or norm_index.get(normalize(base))
                if node is not None:
                    return node
            return amended_etso_target(normalize(designation), norm_index)

        for ref in self.references.by_designation.values():
            if ref.target_designation and not ref.resolved:
                target_node = find_target(ref.target_designation)
                if target_node:
                    ref.target_id = target_node.id
                    ref.resolved = True
                    if ref.target_id:
                        self.references.by_target.setdefault(ref.target_id, []).append(ref)

        # Update inline InternalReferenceNode instances
        def walk(node: Any) -> None:
            if isinstance(node, InternalReferenceNode) and node.target_designation:
                target_node = find_target(node.target_designation)
                if target_node:
                    node.target_id = target_node.id
            for child in getattr(node, "children", []):
                walk(child)

        walk(self.document)

    def _index_designations(self, node: Any, index: dict[str, Any]) -> None:
        if hasattr(node, "designation") and node.designation:
            index.setdefault(node.designation, node)
        if hasattr(node, "erules_id") and node.erules_id:
            index.setdefault(node.erules_id, node)
        for child in getattr(node, "children", []):
            self._index_designations(child, index)

    def _find_node_by_designation(self, node: Any, designation: str) -> Any | None:
        """Find a node by its designation (e.g., CS-VLA.303)."""
        if hasattr(node, 'designation') and node.designation == designation:
            return node
        if hasattr(node, 'erules_id') and node.erules_id == designation:
            return node
        for child in getattr(node, 'children', []):
            result = self._find_node_by_designation(child, designation)
            if result:
                return result
        return None


def parse_easa_document(package: OpcPackage) -> RegulationDocument:
    """Convenience function to parse an EASA document."""
    parser = EasaDocumentParser(package)
    result = parser.parse()
    return result.document