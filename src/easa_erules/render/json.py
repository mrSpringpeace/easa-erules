"""JSON renderer for Regulation AST."""

from typing import Any

from ..contract import SCHEMA_VERSION
from ..model import (
    AcceptableMeansOfComplianceNode,
    AssetCollection,
    BoldNode,
    FigureNode,
    GuidanceNode,
    HeadingNode,
    HyperlinkNode,
    InternalReferenceNode,
    ItalicNode,
    ListItemNode,
    ListNode,
    Node,
    ParagraphNode,
    ReferenceIndex,
    ReferenceNode,
    RegulationDocument,
    RegulationRequirement,
    RegulationSection,
    SubscriptNode,
    SuperscriptNode,
    TableNode,
    TextNode,
)


class JSONRenderer:
    """Renderer for converting Regulation AST to JSON."""

    def __init__(
        self,
        include_assets: bool = True,
        include_references: bool = True,
        provenance: dict[str, Any] | None = None,
    ):
        self.include_assets = include_assets
        self.include_references = include_references
        self.provenance = provenance

    def render(self, doc: RegulationDocument, assets: AssetCollection | None = None,
               references: ReferenceIndex | None = None) -> dict[str, Any]:
        """Render document to JSON-serializable dict."""
        result: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "document": self._render_node(doc),
        }
        if self.provenance is not None:
            result["source"] = self.provenance

        if self.include_assets and assets:
            result["assets"] = assets.to_dict()

        if self.include_references and references:
            result["references"] = references.to_dict()

        return result

    def render_requirement(self, req: RegulationRequirement) -> dict[str, Any]:
        """Render a single requirement to JSON."""
        return self._render_node(req)

    def _render_node(self, node: Node) -> dict[str, Any]:
        """Recursively render node to dict."""
        base = {
            "type": node.type.value,
            "id": node.id,
            "metadata": node.metadata,
        }

        # Add type-specific fields
        if isinstance(node, RegulationDocument):
            base.update({
                "title": node.title,
                "authority": node.authority,
                "version": node.version,
                "document_id": node.document_id,
                "easa_metadata": node.easa_metadata,
            })
        elif isinstance(node, RegulationSection):
            base.update({
                "designation": node.designation,
                "title": node.title,
                "level": node.level,
            })
        elif isinstance(node, RegulationRequirement):
            base.update({
                "designation": node.designation,
                "title": node.title,
                "erules_id": node.erules_id,
                "requirement_type": node.requirement_type,
            })
        elif isinstance(node, GuidanceNode) or isinstance(node, AcceptableMeansOfComplianceNode):
            base.update({
                "designation": node.designation,
                "title": node.title,
                "erules_id": node.erules_id,
            })
        elif isinstance(node, HeadingNode):
            base.update({
                "level": node.level,
                "designation": node.designation,
            })
        elif isinstance(node, ParagraphNode):
            base["text"] = node.get_text()
        elif isinstance(node, ListNode):
            base.update({
                "ordered": node.ordered,
                "start_number": node.start_number,
            })
        elif isinstance(node, ListItemNode):
            base["number"] = node.number
        elif isinstance(node, TableNode):
            base.update({
                "caption": node.caption,
                "headers": self._render_table_content(node.headers),
                "rows": self._render_table_content(node.rows),
            })
        elif isinstance(node, FigureNode):
            base.update({
                "image_path": node.image_path,
                "caption": node.caption,
                "alt_text": node.alt_text,
            })
        elif isinstance(node, ReferenceNode):
            base.update({
                "target_id": node.target_id,
                "target_designation": node.target_designation,
                "ref_type": node.ref_type,
            })
        elif isinstance(node, (TextNode, BoldNode, ItalicNode, SuperscriptNode, SubscriptNode)):
            base["text"] = node.text
        elif isinstance(node, HyperlinkNode):
            base.update({
                "text": node.text,
                "url": node.url,
            })
        elif isinstance(node, InternalReferenceNode):
            base.update({
                "text": node.text,
                "target_id": node.target_id,
                "target_designation": node.target_designation,
            })

        # Render children
        if node.children:
            base["children"] = [self._render_node(child) for child in node.children]

        return base

    def _render_table_content(self, rows: list[list[Any]]) -> list[list[Any]]:
        """Render table rows."""
        result = []
        for row in rows:
            rendered_row = []
            for cell in row:
                if isinstance(cell, list):
                    rendered_cell = [self._render_node(item) for item in cell]
                else:
                    rendered_cell = self._render_node(cell)
                rendered_row.append(rendered_cell)
            result.append(rendered_row)
        return result


def render_json(
    doc: RegulationDocument | Node,
    assets: AssetCollection | None = None,
    references: ReferenceIndex | None = None,
    include_assets: bool = True,
    include_references: bool = True,
    provenance: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Convenience function to render document or a single node to JSON."""
    renderer = JSONRenderer(
        include_assets=include_assets,
        include_references=include_references,
        provenance=provenance,
    )
    if isinstance(doc, RegulationDocument):
        return renderer.render(doc, assets, references)
    if isinstance(doc, _TOPIC_TYPES):
        return _render_topic(renderer, doc)
    return renderer._render_node(doc)


# Everything `extract` can return. One shape for all of them: a CS rule used
# to come back with its text under "content" and an AMC or GM under
# "children", so a consumer reading one key silently got nothing for the other.
_TOPIC_TYPES = (
    RegulationRequirement,
    AcceptableMeansOfComplianceNode,
    GuidanceNode,
    RegulationSection,
)


def _render_topic(renderer: JSONRenderer, node: Node) -> dict[str, Any]:
    """Single-rule extract shape preferred by agent workflows."""
    erules_id = getattr(node, "erules_id", "") or ""
    designation = getattr(node, "designation", "") or ""
    return {
        "type": node.type.value,
        "id": erules_id or node.id,
        "erules_id": erules_id,
        "rule": designation,
        "designation": designation,
        "title": getattr(node, "title", "") or "",
        "metadata": node.metadata,
        "content": [renderer._render_node(child) for child in node.children],
        "references": _outgoing_references(node),
        "footnotes": topic_footnotes(node),
    }


def _parts(node: Node) -> list[Node]:
    """Children, plus the cells of a table (kept in headers/rows, not children)."""
    out = list(node.children)
    if isinstance(node, TableNode):
        for row in [*node.headers, *node.rows]:
            for cell in row:
                out.extend(cell if isinstance(cell, list) else [cell])
    return out


def topic_footnotes(node: Node) -> list[dict[str, Any]]:
    """Footnotes cited in this topic's own text, in citation order.

    ``marker`` is what the text shows ("[^3]", counted in document order; empty
    when the document prints its own mark). Nested topics keep theirs.
    """
    found: list[dict[str, Any]] = []
    seen: set[str] = set()

    def walk(current: Node) -> None:
        for child in _parts(current):
            if isinstance(child, _TOPIC_TYPES):
                continue
            meta = child.metadata or {}
            note_id = meta.get("footnote_id")
            if note_id is not None and note_id not in seen:
                seen.add(note_id)
                found.append({
                    "marker": getattr(child, "text", "") or "",
                    "text": meta.get("footnote", ""),
                })
            walk(child)

    walk(node)
    return found


def _outgoing_references(node: Node) -> list[dict[str, Any]]:
    """Cross-references written in this topic's own text, in reading order.

    Topics nested inside it (a section's rules) are not walked: their
    references belong to them.
    """
    found: list[dict[str, Any]] = []
    # The heading repeats the topic's own designation ("CS 23.2010 …"); that
    # is not a cross-reference.
    own = {node.id, getattr(node, "erules_id", "") or "", getattr(node, "designation", "") or ""} - {""}

    def walk(current: Node) -> None:
        for child in _parts(current):
            if isinstance(child, _TOPIC_TYPES):
                continue
            if isinstance(child, InternalReferenceNode) and (
                child.target_id in own or child.target_designation in own
            ):
                continue
            if isinstance(child, InternalReferenceNode):
                found.append({
                    "target_designation": child.target_designation,
                    "target_id": child.target_id,
                    "raw_text": child.text,
                    "resolved": bool(child.target_id),
                    "reference_type": (child.metadata or {}).get("reference_type", "internal"),
                })
            walk(child)

    walk(node)
    return found
