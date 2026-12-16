"""MCP server exposing the easa-erules toolkit to agent hosts.

Every tool here is a thin wrapper over :mod:`easa_erules.api`, so an answer
obtained over MCP is identical to the one the CLI would print — same envelope,
same ``source`` provenance, same ``status``.

Run it with::

    easa-erules-mcp

Install the optional dependency first::

    pip install "easa-erules[mcp]"

The scope rules that apply to the CLI skills apply here too and are repeated in
the server instructions: this serves **EASA** requirements only and is not a
source for the FAA certification basis.
"""

from __future__ import annotations

from typing import Any

from . import __version__
from .contract import ToolError

INSTRUCTIONS = """\
Authoritative EASA Easy Access Rules (CS-*, AMC, GM) from local, deterministic
conversion of the official XML publications.

Scope: EASA only. This is NOT a source for the FAA certification basis
(14 CFR Part 23, Part 22 / MOSAIC, FAA ACs). CS material may be offered as
comparative context, but say so explicitly. One narrow exception:
`find_standards` with regulation `faa-lsa-standards` reads the FAA's Federal
Register notice of the ASTM standards it accepts for light-sport category
aircraft (MOSAIC): standard, edition, title, the 14 CFR section each is listed
against, and the FAA's notes, as printed. Not the text of 14 CFR part 22.
A CS paragraph and a 14 CFR section that list the same standard share that
standard; say "shared standard", never that they are equivalent.

Every result carries `schema_version`, `status` and `warnings`; results that
read a document also carry `source`, and failures carry `error`.
`status: no_match` means this document, at this amendment, returned nothing —
it is NOT evidence that a requirement does not exist. Never quote a requirement
without the `designation` and `amendment` from the `source` block.

When nothing relevant is found, do not answer "no" or "the document does not
contain it". Say what you searched (terms, document, amendment), that nothing
matched, and that this does not prove absence.

Prefer `query`, `extract` and `refs` over pulling a whole regulation into
context. Find a designation with `query_regulation` first. Do not guess
paragraph numbers from memory. That includes trying numbers known from another
code (CS-23, CS-25, 14 CFR) in `extract_rule` or `rule_references`, and citing
paragraphs of any regulation, including one you were not asked about, that no
tool returned.

`format_unavailable` means EASA publishes that amendment, but not as XML
(often PDF only), so this server cannot read it; offer the XML amendments the
error lists, and the official link in `error.alternatives` for the user to read
themselves. A link is not text: do not describe what that file says.
`list_remote_versions` lists such amendments under `other_format_versions`.

If the text could not be obtained (`not_cached`, `fetch_failed` or any other
failure status), say so and name the status. Do not fill in requirement text,
numbers or paragraph lists from memory, not even as an "unverified" summary.

Industry standards (ASTM): report only the designation, the edition and the
title as an EASA result prints them, with the citing topic and its `source`.
Do not describe what a standard contains, its sections or requirements, and
do not add standards, editions, titles or links between regulations that no
tool returned.
"""


def _build_server() -> Any:
    try:
        from mcp.server.mcpserver import MCPServer
    except ImportError as exc:  # pragma: no cover - depends on optional extra
        raise SystemExit(
            "The MCP server needs the 'mcp' package.\n"
            "Install it with:  pip install \"easa-erules[mcp]\""
        ) from exc

    from . import api

    server = MCPServer(
        name="easa-erules",
        version=__version__,
        instructions=INSTRUCTIONS,
    )

    def guard(fn: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Turn a typed failure into a payload instead of a transport error."""
        try:
            result: dict[str, Any] = fn(*args, **kwargs)
        except ToolError as exc:
            return exc.to_dict()
        return result

    async def async_guard(fn: Any, *args: Any, **kwargs: Any) -> dict[str, Any]:
        """Run the shared synchronous application operation."""
        return guard(fn, *args, **kwargs)

    @server.tool()
    async def list_regulations() -> dict[str, Any]:
        """List the built-in catalog of EASA publications this server can serve."""
        return await async_guard(api.list_regulations)

    @server.tool()
    async def regulation_info(doc_id: str) -> dict[str, Any]:
        """Catalog entry and local cache state for one publication (id or alias)."""
        return await async_guard(api.regulation_info, doc_id)

    @server.tool()
    async def list_cached_versions(
        doc_id: str,
        verify_integrity: bool = False,
    ) -> dict[str, Any]:
        """List cached amendments without network access."""
        return await async_guard(api.list_cached_versions, doc_id, verify_integrity=verify_integrity)

    @server.tool()
    async def list_remote_versions(doc_id: str) -> dict[str, Any]:
        """List XML amendments currently published by EASA."""
        return await async_guard(api.list_remote_versions, doc_id)

    @server.tool()
    async def check_regulation_version(
        doc_id: str,
        version: str,
        deep: bool = False,
    ) -> dict[str, Any]:
        """Verify one cached amendment and compare it with EASA."""
        return await async_guard(api.check_regulation_version, doc_id, version, deep=deep)

    @server.tool()
    async def document_outline(regulation: str, version: str) -> dict[str, Any]:
        """Lightweight ordered navigation tree for a pinned version."""
        return await async_guard(api.document_outline, regulation, version)

    @server.tool()
    async def get_rule_context(
        regulation: str,
        version: str,
        node_id: str | None = None,
        designation: str | None = None,
    ) -> dict[str, Any]:
        """Rule/AMC/GM with breadcrumb, neighbours, relations and references."""
        return await async_guard(
            api.get_rule_context,
            regulation,
            version=version,
            node_id=node_id,
            designation=designation,
        )

    @server.tool()
    async def get_asset(regulation: str, asset_name: str, version: str) -> dict[str, Any]:
        """Return one parser-known asset as base64."""
        return await async_guard(api.get_asset, regulation, asset_name, version)

    @server.tool()
    async def extract_rule(
        regulation: str,
        rule: str,
        version: str | None = None,
        fetch: bool = False,
        content_offset: int = 0,
        max_chars: int = 30000,
    ) -> dict[str, Any]:
        """Return one rule, AMC or GM verbatim, by designation (e.g. CS-VLA.303).

        `rule` may also be the `id` of a search hit (annex parts and
        attachments have no designation). `regulation` is a catalog id/alias
        (cs-vla) or a local XML path. Set `fetch` to download the publication
        if it is not cached yet. A long item comes in pages: when the result
        has `content_page.next_offset`, call again with that `content_offset`
        to read the rest before quoting the item as complete.
        """
        return await async_guard(
            api.extract_rule,
            regulation,
            rule,
            version=version,
            auto_fetch=fetch,
            content_offset=content_offset,
            max_chars=max_chars,
        )

    @server.tool()
    async def query_regulation(
        regulation: str,
        query: str,
        limit: int = 20,
        version: str | None = None,
        fetch: bool = False,
        offset: int = 0,
        material_categories: list[str] | None = None,
        structure_kinds: list[str] | None = None,
        within_node_id: str | None = None,
        has_table: bool | None = None,
        has_figure: bool | None = None,
        fields: list[str] | None = None,
    ) -> dict[str, Any]:
        """Full-text search within one publication. Use this to find the rule first."""
        return await async_guard(
            api.query_regulation,
            regulation,
            query,
            limit=limit,
            offset=offset,
            material_categories=material_categories,
            structure_kinds=structure_kinds,
            within_node_id=within_node_id,
            has_table=has_table,
            has_figure=has_figure,
            fields=fields,
            version=version,
            auto_fetch=fetch,
        )

    @server.tool()
    async def rule_references(
        regulation: str,
        rule: str,
        version: str | None = None,
        fetch: bool = False,
    ) -> dict[str, Any]:
        """Outgoing and incoming cross-references for a rule.

        `rule` may also be an industry standard ("ASTM F2245"): the result then
        lists every topic citing any edition of it under `referenced_by`.
        """
        return await async_guard(
            api.rule_references, regulation, rule, version=version, auto_fetch=fetch
        )

    @server.tool()
    async def diff_regulation(
        regulation: str,
        from_version: str,
        to_version: str | None = None,
        rule: str | None = None,
        changes: list[str] | None = None,
        limit: int = 100,
        offset: int = 0,
        fetch: bool = False,
    ) -> dict[str, Any]:
        """What changed between two versions (slugs from list_cached_versions).

        Without `rule`: topics added, removed or changed, designations and
        flags only, with counts in `summary`. With `rule`: that topic's
        changed blocks (old and new text). `formatting_changed` means the
        wording is the same; `stamps_only` means only lines such as
        "[Amdt 23/6]" or "ED Decision ..." changed. `source` holds
        provenance for both sides as `from` and `to`; cite both.
        """
        return await async_guard(
            api.diff_regulation,
            regulation,
            from_version,
            to_version,
            rule=rule,
            changes=changes,
            limit=limit,
            offset=offset,
            auto_fetch=fetch,
        )

    from .standards import standards_enabled

    if standards_enabled():

        @server.tool()
        async def find_standards(
            standard: str | None = None,
            regulation: str | None = None,
            version: str | None = None,
            rule: str | None = None,
            edition: str | None = None,
            limit: int = 200,
            offset: int = 0,
            fetch: bool = False,
            compare: bool = False,
        ) -> dict[str, Any]:
            """Where EASA text cites an industry standard (ASTM), and in which edition.

            `standard` ("F2245", "ASTM F2245-12d") alone searches every cached
            EASA publication. `regulation` limits it to one; without `standard`
            it lists every standard that publication cites. `regulation` +
            `rule` gives the standards of that rule and its related AMC/GM.
            `regulation="faa-lsa-standards"` reads instead the FAA-accepted
            standards (Federal Register NOA) per aircraft category; `rule` is
            then a 14 CFR section ("§ 22.110"). Read its `notes`: an FAA note
            can add a standard to a section or take one out.
            `compare=true` adds `shared`: for each standard in the result,
            where the other authority lists the same standard number (EASA
            result → FAA notices; FAA result → cached EASA publications), and
            `only_this_side`. Call such a link a "shared standard", never an
            equivalence of a CS paragraph and a 14 CFR section; give both
            editions as printed and do not say whether they are the same.
            Results carry the standard, the edition and the title only as the
            EASA text prints them (`edition`/`title` null when it does not).
            Say nothing about the content, sections or requirements of a
            standard: they are not in this data, and must not come from memory.
            """
            return await async_guard(
                api.find_standards,
                standard,
                regulation=regulation,
                version=version,
                rule=rule,
                edition=edition,
                limit=limit,
                offset=offset,
                auto_fetch=fetch,
                compare=compare,
            )

    @server.tool()
    async def fetch_regulation(
        doc_id: str,
        version: str | None = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """Download a publication from EASA into the local cache. Needs network access."""
        return await async_guard(api.fetch_regulation, doc_id, version=version, force=force)

    return server


def main() -> None:
    """Entry point for the ``easa-erules-mcp`` console script (stdio transport)."""
    _build_server().run()


if __name__ == "__main__":
    main()
