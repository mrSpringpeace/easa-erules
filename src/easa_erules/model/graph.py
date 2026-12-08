"""Reference graph utilities (outgoing / incoming edges)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from .node import (
    AcceptableMeansOfComplianceNode,
    GuidanceNode,
    InternalReferenceNode,
    RegulationDocument,
    RegulationRequirement,
    RegulationSection,
)


@dataclass(slots=True)
class RefEdge:
    source_designation: str
    source_id: str
    target_designation: str
    target_id: str
    raw_text: str
    resolved: bool
    #: "internal" (a topic of this document) or "standard" (ASTM; never resolved)
    reference_type: str = "internal"

    def to_dict(self) -> dict[str, Any]:
        return {
            "source_designation": self.source_designation,
            "source_id": self.source_id,
            "target_designation": self.target_designation,
            "target_id": self.target_id,
            "raw_text": self.raw_text,
            "resolved": self.resolved,
            "reference_type": self.reference_type,
        }


@dataclass(slots=True)
class RefNodeGraph:
    designation: str
    node_id: str
    title: str
    references: list[RefEdge] = field(default_factory=list)
    referenced_by: list[RefEdge] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "designation": self.designation,
            "id": self.node_id,
            "title": self.title,
            "references": [e.to_dict() for e in self.references],
            "referenced_by": [e.to_dict() for e in self.referenced_by],
        }

    def to_text_tree(self) -> str:
        lines = [self.designation or self.node_id]
        if self.references:
            lines.append("├── references → " + ", ".join(
                e.target_designation or e.target_id for e in self.references
            ))
        else:
            lines.append("├── references → (none)")
        if self.referenced_by:
            lines.append("└── referenced-by → " + ", ".join(
                e.source_designation or e.source_id for e in self.referenced_by
            ))
        else:
            lines.append("└── referenced-by → (none)")
        return "\n".join(lines)


def build_reference_graph(doc: RegulationDocument) -> dict[str, RefNodeGraph]:
    """Build designation → RefNodeGraph for all topics in the document."""
    topics: dict[str, RefNodeGraph] = {}
    by_id: dict[str, RefNodeGraph] = {}
    edges: list[RefEdge] = []

    def register_topic(node: Any) -> RefNodeGraph:
        des = getattr(node, "designation", "") or getattr(node, "erules_id", "") or node.id
        g = RefNodeGraph(
            designation=getattr(node, "designation", "") or des,
            node_id=node.id or des,
            title=getattr(node, "title", "") or "",
        )
        topics[g.designation] = g
        if g.node_id:
            by_id[g.node_id] = g
        erules = getattr(node, "erules_id", "") or ""
        if erules and erules not in topics:
            topics[erules] = g
        return g

    from ..normalize.refdetect import is_table_of_contents

    def walk(node: Any, current_topic: RefNodeGraph | None) -> None:
        if isinstance(node, RegulationSection) and is_table_of_contents(node):
            # Its entries link to every rule (UAS: Word hyperlinks), but a
            # table of contents cites nothing.
            return
        if isinstance(
            node,
            (
                RegulationRequirement,
                GuidanceNode,
                AcceptableMeansOfComplianceNode,
                RegulationSection,
            ),
        ):
            current_topic = register_topic(node)

        if isinstance(node, InternalReferenceNode) and current_topic is not None:
            edges.append(
                RefEdge(
                    source_designation=current_topic.designation,
                    source_id=current_topic.node_id,
                    target_designation=node.target_designation or "",
                    target_id=node.target_id or "",
                    raw_text=node.text or node.target_designation or "",
                    resolved=bool(node.target_id),
                    reference_type=(node.metadata or {}).get("reference_type", "internal"),
                )
            )

        for child in getattr(node, "children", []) or []:
            walk(child, current_topic)

    walk(doc, None)

    for edge in edges:
        src = topics.get(edge.source_designation) or by_id.get(edge.source_id)
        if src:
            src.references.append(edge)
        tgt = None
        if edge.target_designation:
            tgt = topics.get(edge.target_designation)
        if tgt is None and edge.target_id:
            tgt = by_id.get(edge.target_id)
        if tgt:
            tgt.referenced_by.append(edge)

    return topics


def lookup_refs(doc: RegulationDocument, designation: str) -> RefNodeGraph | None:
    """Return the reference graph node for a designation (case-insensitive).

    A standard ("ASTM F2245", "F2245-12d") is not a topic of the document; it
    returns a node whose ``referenced_by`` lists every topic citing any
    edition of it, and whose ``references`` is empty.
    """
    from ..normalize.refdetect import standard_number

    graph = build_reference_graph(doc)
    if designation in graph:
        return graph[designation]
    number = standard_number(designation)
    if number:
        # Each topic is in the graph under its designation and its ERules id.
        topics = {id(node): node for node in graph.values()}.values()
        # One entry per topic and edition cited, however often the text repeats it.
        citing: dict[tuple[str, str], RefEdge] = {}
        for topic in topics:
            for edge in topic.references:
                if edge.reference_type == "standard" and standard_number(edge.target_designation) == number:
                    citing.setdefault((edge.source_id, edge.target_designation), edge)
        if not citing:
            return None
        return RefNodeGraph(
            designation=f"ASTM {number}",
            node_id="",
            title="Industry standard (not part of this document)",
            referenced_by=list(citing.values()),
        )
    from ..util.slugify import normalize_designation

    # Raw and canonical form, so "CS-VLA 725" (as the text prints it) finds
    # CS-VLA.725 — the same rule as api.find_rules.
    needles = {designation.replace(" ", "-").upper()}
    canonical = normalize_designation(designation)
    if canonical:
        needles.add(canonical.replace(" ", "-").upper())
    for key, node in graph.items():
        if key.replace(" ", "-").upper() in needles:
            return node
        if node.node_id.replace(" ", "-").upper() in needles:
            return node
    return None
