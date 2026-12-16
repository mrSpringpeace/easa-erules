"""Agent-facing operations, independent of any particular front end.

The CLI and the MCP server are both thin shells over this module, so a rule
extracted through either one comes back byte-identical — same envelope, same
provenance, same status. Everything here either returns an envelope (see
:mod:`easa_erules.contract`) or raises :class:`ToolError`.
"""

from __future__ import annotations

import base64
import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .contract import Status, ToolError, envelope
from .parser import ParseResult
from .sources.provenance import SourceProvenance, build_provenance


def _reject_if_not_convertible(source: str) -> None:
    """Fail early and clearly for catalog entries EASA publishes only as PDF."""
    from .sources.registry import get_source

    try:
        entry = get_source(source)
    except KeyError:
        return
    from .noa import NOA_TYPE

    if entry.get("type") == NOA_TYPE:
        raise ToolError(
            Status.ERROR,
            f"{entry['id']} is a list of FAA-accepted standards, not regulation text. "
            f"Read it with: easa-erules standards --doc {entry['id']}",
            source=source,
        )
    if entry.get("xml_available") is False:
        raise ToolError(
            Status.ERROR,
            f"{entry['id']} is published by EASA as PDF only — there is no XML "
            f"export to parse. See {entry.get('landing_page', 'the EASA document library')}.",
            source=source,
        )


def authority_of(source: str) -> str:
    """Authority for a catalog id/alias; empty string for plain file paths."""
    from .sources.registry import get_source

    try:
        return str(get_source(source).get("authority", "")).upper()
    except KeyError:
        return ""


def resolve_source_path(
    source: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
) -> Path:
    """Resolve a source argument (path, registry id or alias) to a local file."""
    import httpx

    from .sources import resolve_local_source
    from .sources.registry import resolve_source_id
    from .sources.resolver import FormatUnavailableError, VersionPinError

    known = True
    try:
        resolve_source_id(source)
    except KeyError:
        known = Path(source).exists()

    _reject_if_not_convertible(source)

    if authority_of(source) == "FAA":
        path = _resolve_faa_path(source, version=version, auto_fetch=auto_fetch)
        _verify_resolved_integrity(path)
        return path

    try:
        path = resolve_local_source(source, version=version, auto_fetch=auto_fetch)
        _verify_resolved_integrity(path)
        return path
    except FileNotFoundError as exc:
        if not known:
            raise ToolError(
                Status.ERROR,
                f"Unknown source: {source}. Run 'easa-erules list' to see the catalog.",
                source=source,
            ) from exc
        raise ToolError(Status.NOT_CACHED, str(exc), source=source) from exc
    except FormatUnavailableError as exc:
        raise _format_unavailable(exc, source) from exc
    except VersionPinError as exc:
        raise ToolError(Status.ERROR, str(exc), source=source) from exc
    except LookupError as exc:
        raise ToolError(Status.SOURCE_DRIFT, str(exc), source=source) from exc
    except httpx.HTTPError as exc:
        raise ToolError(Status.FETCH_FAILED, f"Download failed: {exc}", source=source) from exc


def _publication_link(pub: Any, generations: int = 1) -> dict[str, Any]:
    """An EASA publication this server cannot convert: where to get it, nothing more."""
    return {
        "version_label": pub.version_label,
        "version_slug": pub.version_slug,
        "format": pub.format,
        "convertible": False,
        "download_url": pub.download_url,
        "filename": pub.filename,
        "publisher_md5": pub.md5,
        "generated_at": pub.generated_at,
        "notes": pub.notes,
        "generations": generations,
    }


def _format_unavailable(exc: Any, source: str) -> ToolError:
    """``format_unavailable`` with links to what EASA does publish for the version."""
    return ToolError(
        Status.FORMAT_UNAVAILABLE,
        str(exc),
        source=source,
        alternatives=[_publication_link(pub) for pub in exc.alternatives],
    )


def _verify_resolved_integrity(path: Path) -> None:
    """Verify a sidecar hash before ordinary cached reads."""
    import yaml

    from .sources.inventory import sha256_file

    meta_path = path.with_name("meta.yaml")
    if not meta_path.is_file():
        return
    try:
        metadata = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise ToolError(
            Status.ERROR,
            f"Cached source metadata is unreadable: {exc}",
            source=str(path),
        ) from exc
    expected = (metadata.get("integrity") or {}).get("sha256")
    if not expected:
        raise ToolError(
            Status.ERROR,
            "Cached source metadata does not contain an integrity SHA-256.",
            source=str(path),
        )
    actual = sha256_file(path)
    if actual != expected:
        raise ToolError(
            Status.INTEGRITY_ERROR,
            "Cached source SHA-256 does not match meta.yaml.",
            source=str(path),
            expected_sha256=expected,
            actual_sha256=actual,
        )


def _resolve_faa_path(
    source: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
) -> Path:
    """Cache lookup / eCFR download for an FAA catalog entry."""
    import httpx

    from .adapters.faa import FaaEcfrAdapter
    from .sources.cache import document_cache_dir, version_cache_dir
    from .sources.registry import resolve_source_id

    key = resolve_source_id(source)
    cached = (
        version_cache_dir(key, version) / "source.xml"
        if version
        else document_cache_dir(key) / "source.xml"
    )
    if cached.is_file():
        return cached

    if not auto_fetch:
        raise ToolError(
            Status.NOT_CACHED,
            f"Source '{key}' is registered but not available in the local cache. "
            f"Run: easa-erules fetch {key}" + (f" --version {version}" if version else ""),
            source=source,
        )

    try:
        return FaaEcfrAdapter().fetch(key, version=version)
    except httpx.HTTPError as exc:
        raise ToolError(Status.FETCH_FAILED, f"eCFR download failed: {exc}", source=source) from exc
    except ValueError as exc:
        raise ToolError(Status.ERROR, str(exc), source=source) from exc


def resolve_noa_path(
    source: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
    force: bool = False,
) -> Path:
    """Cache lookup / Federal Register download for an accepted-standards source."""
    import httpx

    from .noa import fetch_noa
    from .sources.cache import document_cache_dir, version_cache_dir
    from .sources.registry import get_source

    entry = get_source(source)
    key = entry["id"]
    cached = (
        version_cache_dir(key, version) / "source.xml"
        if version
        else document_cache_dir(key) / "source.xml"
    )
    if cached.is_file() and not force:
        _verify_resolved_integrity(cached)
        return cached
    if not auto_fetch:
        raise ToolError(
            Status.NOT_CACHED,
            f"Source '{key}' is registered but not available in the local cache. "
            f"Run: easa-erules fetch {key}" + (f" --version {version}" if version else ""),
            source=source,
        )
    try:
        return fetch_noa(entry, version=version)
    except httpx.HTTPError as exc:
        raise ToolError(
            Status.FETCH_FAILED, f"Federal Register download failed: {exc}", source=source
        ) from exc
    except ValueError as exc:
        raise ToolError(Status.ERROR, str(exc), source=source) from exc


def parse_source(
    source: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
) -> tuple[ParseResult, Path]:
    """Resolve, load and parse in one step, picking the parser from the source."""
    path = resolve_source_path(source, version=version, auto_fetch=auto_fetch)
    try:
        from .memory import parse_cached

        return parse_cached(path), path
    except Exception as exc:
        raise ToolError(Status.PARSE_ERROR, f"Parse error: {exc}", source=str(path)) from exc


def document_key(source: str, source_path: Path) -> str:
    """Registry id when the argument names a catalog entry, else the file stem."""
    from .sources.registry import resolve_source_id

    try:
        return resolve_source_id(source)
    except KeyError:
        return source_path.stem


def provenance_for(source: str, source_path: Path, document: Any) -> SourceProvenance:
    """Provenance tuple for a resolved source."""
    return build_provenance(
        source_path,
        document_key=document_key(source, source_path),
        document=document,
    )


def find_rules(node: Any, designation: str) -> list[Any]:
    """Every node matching a designation or ERules id (case/space insensitive).

    Usually one. An AMC or GM that covers several rules is printed once under
    each of them with the same ERulesId, so a lookup by id legitimately finds
    the same item several times.
    """
    # Also the canonical form, so "CS-VLA 725" (as the text prints it) finds
    # CS-VLA.725. Agents copy designations from the wording; without this
    # they got no_match and had to guess the dot form.
    from .util.slugify import normalize_designation

    def keys(value: str) -> set[str]:
        out = {value.replace(" ", "-").upper()}
        canonical = normalize_designation(value)
        if canonical:
            out.add(canonical.replace(" ", "-").upper())
        return out

    needles = keys(designation)
    found: list[Any] = []

    def matches(n: Any) -> bool:
        # A search hit's id: annex parts and attachments have no designation.
        if designation and getattr(n, "id", None) == designation:
            return True
        for attr in ("designation", "erules_id"):
            val = getattr(n, attr, None)
            if val and keys(val) & needles:
                return True
        return False

    def walk(n: Any) -> None:
        if matches(n):
            found.append(n)
            # Not into its own subtree: a heading inside the item that repeats
            # its designation is the item's title, not a second occurrence.
            # (CS-ETSO: every ETSO topic opens with a heading "ETSO-C1e"; seen
            # 2026-11-06, 277 of 277.) Repeats under other rules are siblings
            # in other subtrees and are still all found.
            return
        for child in getattr(n, "children", []):
            walk(child)

    walk(node)
    return found


def find_rule(node: Any, designation: str) -> Any | None:
    """First node matching a designation or ERules id, or None."""
    matches = find_rules(node, designation)
    return matches[0] if matches else None


# --- Operations ------------------------------------------------------------


def clear_memory_cache() -> dict[str, Any]:
    """Clear the bounded in-process parse cache."""
    from .memory import clear_memory_cache as clear

    clear()
    return envelope(Status.OK, cache={"size": 0})


def list_regulations() -> dict[str, Any]:
    """Built-in catalog of regulation sources (EASA and FAA)."""
    from .sources import list_sources

    return envelope(Status.OK, regulations=list_sources())


def regulation_info(doc_id: str) -> dict[str, Any]:
    """Catalog entry plus local cache state for one publication."""
    from .sources import get_source
    from .sources.downloader import EasaDownloader

    try:
        source = get_source(doc_id)
    except KeyError as exc:
        raise ToolError(
            Status.ERROR,
            f"Unknown document: {doc_id}. Run 'easa-erules list' to see the catalog.",
            source=doc_id,
        ) from exc

    downloader = EasaDownloader()
    try:
        cached = downloader.local_source_path(source["id"])
    finally:
        downloader.close()

    versions = list_cached_versions(source["id"])["versions"]
    return envelope(
        Status.OK,
        regulation=dict(source),
        cached=str(cached) if cached else None,
        versions=versions,
    )


def list_cached_versions(
    doc_id: str,
    verify_integrity: bool = False,
) -> dict[str, Any]:
    """Return the local version inventory without any network access."""
    from .sources.inventory import list_cached_version_records
    from .sources.registry import resolve_source_id

    try:
        key = resolve_source_id(doc_id)
    except KeyError as exc:
        raise ToolError(Status.ERROR, f"Unknown document: {doc_id}", source=doc_id) from exc
    records = list_cached_version_records(key, verify_integrity=verify_integrity)
    # An empty inventory is "not downloaded", not "ok with nothing in it":
    # an agent reading ok + [] could take it as "this document has no versions".
    return envelope(
        Status.OK if records else Status.NOT_CACHED,
        document_id=key,
        verify_integrity=verify_integrity,
        versions=[item.to_dict() for item in records],
    )


def list_remote_versions(doc_id: str) -> dict[str, Any]:
    """Discover remotely published EASA versions in newest-first order."""
    import httpx

    from .sources.registry import get_source
    from .sources.resolver import EasaSourceResolver, _publication_sort_key, newest_per_version

    try:
        entry = get_source(doc_id)
    except KeyError as exc:
        raise ToolError(Status.ERROR, f"Unknown document: {doc_id}", source=doc_id) from exc

    convertible = entry.get("xml_available") is not False
    if not convertible:
        return envelope(
            Status.OK,
            document_id=entry["id"],
            convertible=False,
            landing_page=entry.get("landing_page"),
            versions=[],
            other_format_versions=[],
        )
    if str(entry.get("authority", "")).upper() != "EASA":
        raise ToolError(
            Status.ERROR,
            "Remote version inventory is currently supported for EASA publications only.",
            source=doc_id,
        )

    checked_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        with EasaSourceResolver() as resolver:
            resolved = resolver.resolve(entry["id"], preferred_format="xml")
    except httpx.HTTPError as exc:
        raise ToolError(
            Status.FETCH_FAILED,
            f"Remote version lookup failed: {exc}",
            source=doc_id,
        ) from exc
    except (LookupError, ValueError) as exc:
        raise ToolError(Status.SOURCE_DRIFT, str(exc), source=doc_id) from exc

    inventory = resolved.inventory
    xml_versions = [pub for pub in resolved.publications if pub.format == "xml"]
    if not xml_versions:
        where = (
            "publication-history.xml" if inventory == "publication_history" else resolved.landing_page
        )
        raise ToolError(
            Status.SOURCE_DRIFT,
            f"No XML publications found in {where}",
            source=doc_id,
        )
    xml_versions.sort(key=_publication_sort_key, reverse=True)
    latest_slug = xml_versions[0].version_slug
    # One row per version slug: when a version was generated more than once,
    # the newest generation is the row and the count says how many exist.
    rows: dict[str, dict[str, Any]] = {}
    for pub in xml_versions:
        row = rows.get(pub.version_slug)
        if row is not None:
            row["generations"] += 1
            continue
        rows[pub.version_slug] = {
            "version_label": pub.version_label,
            "version_slug": pub.version_slug,
            "format": pub.format,
            "download_url": pub.download_url,
            "filename": pub.filename,
            "reported_size": pub.size,
            "inventory": inventory,
            "publisher_md5": pub.md5,
            "generated_at": pub.generated_at,
            "history_file_name": pub.history_file_name,
            "notes": pub.notes,
            "generations": 1,
            "is_latest": pub.version_slug == latest_slug,
            "checked_at": checked_at,
        }
    # Versions with no XML at all (CS-23 Initial issue to Amendment 5 / Issue 2
    # are PDF only): listed apart, with the official link, so they are neither
    # hidden nor offered as something this server can read.
    no_xml = [pub for pub in resolved.publications if pub.version_slug not in rows]
    generations: dict[tuple[str, str], int] = {}
    for pub in no_xml:
        key = (pub.version_slug, pub.format)
        generations[key] = generations.get(key, 0) + 1
    other_format_versions = [
        _publication_link(pub, generations[(pub.version_slug, pub.format)])
        for pub in newest_per_version(no_xml)
    ]
    return envelope(
        Status.OK,
        warnings=list(resolved.warnings),
        document_id=entry["id"],
        convertible=True,
        landing_page=resolved.landing_page,
        inventory=inventory,
        checked_at=checked_at,
        versions=list(rows.values()),
        other_format_versions=other_format_versions,
    )


def check_regulation_version(
    doc_id: str,
    version: str,
    deep: bool = False,
) -> dict[str, Any]:
    """Verify one exact local amendment and compare it with EASA's inventory."""
    import httpx

    from .sources.downloader import (
        EasaDownloader,
        _extract_xml_payload,
        verify_publisher_md5,
    )
    from .sources.inventory import resolve_cached_version
    from .sources.registry import resolve_source_id
    from .sources.resolver import _publication_sort_key

    try:
        key = resolve_source_id(doc_id)
    except KeyError as exc:
        raise ToolError(Status.ERROR, f"Unknown document: {doc_id}", source=doc_id) from exc
    local = resolve_cached_version(key, version, verify_integrity=True)
    if local is None:
        raise ToolError(
            Status.NOT_CACHED,
            f"Exact cached version not found: {key}/{version}",
            source=doc_id,
        )
    if local.integrity_state == "mismatch":
        raise ToolError(
            Status.INTEGRITY_ERROR,
            "Cached source SHA-256 does not match meta.yaml.",
            source=str(local.source_path),
            expected_sha256=local.sha256,
            actual_sha256=local.actual_sha256,
        )
    if local.integrity_state != "ok":
        raise ToolError(
            Status.ERROR,
            f"Cached version cannot be verified: {local.integrity_state}",
            source=str(local.source_path),
        )

    checked_at = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    warnings: list[str] = []
    latest_slug: str | None = None
    remote_same: dict[str, Any] | None = None
    matched_by: str | None = None  # "version_slug" | "publisher_md5"
    remote_sha: str | None = None
    state = "unknown"
    try:
        remote = list_remote_versions(key)
        versions = remote["versions"]
        latest_slug = next(
            (item["version_slug"] for item in versions if item["is_latest"]),
            None,
        )
        remote_same = next(
            (item for item in versions if item["version_slug"] == local.version_slug),
            None,
        )
        if remote_same is not None:
            matched_by = "version_slug"
        # The cached ZIP's MD5 names its generation exactly in
        # publication-history.xml, also when the slug differs (a copy fetched
        # through the landing page before 0.4, e.g. CS-23 "amendment-6", which
        # the history calls "amendment-6-issue-5").
        local_zip = local.source_path.with_name("original.zip")
        local_md5 = (
            hashlib.md5(local_zip.read_bytes(), usedforsecurity=False).hexdigest()
            if local_zip.is_file()
            else None
        )
        if remote_same is None and local_md5:
            remote_same = next(
                (item for item in versions if item.get("publisher_md5") == local_md5), None
            )
            if remote_same is not None:
                matched_by = "publisher_md5"
        if remote_same is None:
            # "amendment-5" cached via the landing page vs "amendment-5-issue-3"
            # in the history: accepted only when exactly one remote slug fits.
            prefixed = [
                item for item in versions
                if str(item["version_slug"]).startswith(local.version_slug + "-")
            ]
            if len(prefixed) == 1:
                remote_same = prefixed[0]
                matched_by = "version_slug_prefix"
        if remote_same is None:
            state = "remote_version_missing"
        else:
            meta_source = (local.metadata or {}).get("source") or {}
            local_inventory = meta_source.get("inventory") or "landing_page"
            remote_inventory = remote_same.get("inventory") or "landing_page"
            remote_md5 = remote_same.get("publisher_md5")
            comparable = True
            if remote_md5 and local_md5 == remote_md5:
                # The very file EASA lists: identical, whatever the URL says.
                shallow_changed = False
            elif remote_md5 and local_md5 and meta_source.get("publisher_md5"):
                # Both from the history and the MD5 moved: EASA regenerated it.
                shallow_changed = True
            elif local_inventory != remote_inventory:
                # Landing-page ZIPs can repackage identical XML (CS-23 Amdt 5:
                # different ZIP MD5, byte-identical XML, checked 2026-11-06), so
                # neither the MD5 nor the URL says anything here. Deep decides.
                comparable = False
                shallow_changed = False
                warnings.append(
                    f"shallow_check_not_comparable: local copy came from {local_inventory}, "
                    f"remote listing from {remote_inventory}; run with deep=True"
                )
            else:
                shallow_changed = any(
                    expected not in (None, "") and actual not in (None, "") and expected != actual
                    for expected, actual in (
                        (meta_source.get("download_url"), remote_same.get("download_url")),
                        (meta_source.get("format"), remote_same.get("format")),
                        (meta_source.get("reported_size"), remote_same.get("reported_size")),
                    )
                )
            if deep:
                with EasaDownloader() as downloader:
                    resolved = downloader.resolver.resolve(key, preferred_format="xml")
                    publication = next(
                        (
                            pub
                            for pub in sorted(
                                resolved.publications, key=_publication_sort_key, reverse=True
                            )
                            if pub.format == "xml"
                            and pub.version_slug == remote_same["version_slug"]
                        ),
                        None,
                    )
                    if publication is None:
                        state = "remote_version_missing"
                    else:
                        raw = downloader._download_bytes(publication.download_url)
                        verify_publisher_md5(raw, publication)
                        xml_bytes, _ = _extract_xml_payload(raw, publication)
                        remote_sha = hashlib.sha256(xml_bytes).hexdigest()
                        shallow_changed = shallow_changed or remote_sha != local.actual_sha256
            if state != "remote_version_missing":
                if shallow_changed:
                    state = "remote_changed"
                elif latest_slug and latest_slug != remote_same["version_slug"]:
                    state = "update_available"
                elif not comparable and remote_sha is None:
                    state = "unknown"
                else:
                    state = "current"
    except (ToolError, httpx.HTTPError, LookupError, ValueError) as exc:
        warnings.append("remote_check_failed")
        warnings.append(str(exc))

    return envelope(
        Status.OK,
        warnings=warnings,
        document_id=key,
        local=local.to_dict(),
        freshness={
            "state": state,
            "local_version_slug": local.version_slug,
            "remote_version_slug": remote_same["version_slug"] if remote_same else None,
            "matched_by": matched_by,
            "latest_remote_version_slug": latest_slug,
            "same_version_remote_sha256": remote_sha,
            "checked_at": checked_at,
            "deep_verified": bool(deep and remote_sha),
        },
    )


def delete_cached_version(doc_id: str, version_slug: str) -> dict[str, Any]:
    """Delete exactly one cached version and its version-specific index."""
    from .sources.cache import delete_version_directory
    from .sources.inventory import resolve_cached_version
    from .sources.registry import resolve_source_id

    try:
        key = resolve_source_id(doc_id)
    except KeyError as exc:
        raise ToolError(Status.ERROR, f"Unknown document: {doc_id}", source=doc_id) from exc
    cached = resolve_cached_version(key, version_slug)
    if cached is None or cached.version_slug != version_slug:
        raise ToolError(
            Status.NOT_CACHED,
            f"Exact cached version not found: {key}/{version_slug}",
            source=doc_id,
        )
    try:
        result = delete_version_directory(key, version_slug)
    except (ValueError, FileNotFoundError, OSError) as exc:
        raise ToolError(Status.ERROR, str(exc), source=doc_id) from exc
    try:
        from .memory import clear_memory_cache

        clear_memory_cache(cached.source_path)
    except ImportError:  # pragma: no cover
        pass
    return envelope(Status.OK, **result)


def document_outline(source: str, version: str) -> dict[str, Any]:
    """Return the lightweight structural/navigation tree for one pinned version."""
    from .navigation import build_navigation

    result, source_path = parse_source(source, version=version, auto_fetch=False)
    prov = provenance_for(source, source_path, result.document)
    navigation = build_navigation(result.document)
    return envelope(
        Status.OK,
        source=prov.to_dict(),
        warnings=prov.warnings,
        document={
            "id": document_key(source, source_path),
            "title": result.document.title,
            "version_slug": prov.version_slug or version,
        },
        outline=navigation.outline,
    )


def get_rule_context(
    source: str,
    *,
    version: str,
    node_id: str | None = None,
    designation: str | None = None,
) -> dict[str, Any]:
    """Return one rule/AMC/GM plus navigation, relations and references."""
    from .navigation import build_navigation
    from .relations import build_relationship_map, identity_key
    from .render import render_html_fragment
    from .render.text import feature_flags, plain_text

    if (node_id is None) == (designation is None):
        raise ToolError(
            Status.ERROR,
            "Provide exactly one of node_id or designation.",
            source=source,
        )
    result, source_path = parse_source(source, version=version, auto_fetch=False)
    prov = provenance_for(source, source_path, result.document)
    navigation = build_navigation(result.document)
    if node_id is not None:
        matches = [node for node in navigation.navigable if node.id == node_id]
    else:
        matches = find_rules(result.document, designation or "")

    warnings = list(prov.warnings)
    if len(matches) > 1:
        warnings.append("repeated_in_source")
    if not matches:
        return envelope(
            Status.NO_MATCH,
            source=prov.to_dict(),
            warnings=warnings,
            query={"node_id": node_id, "designation": designation},
            item=None,
            breadcrumb=[],
            previous=None,
            next=None,
            related={"requirements": [], "amc": [], "gm": []},
            references={"outgoing": [], "incoming": []},
        )

    node = matches[0]
    key = document_key(source, source_path)
    relation_map = build_relationship_map(result.document, result.references)
    related = relation_map.related_for(node)
    positions = [i for i, item in enumerate(navigation.navigable) if item is node]
    position = positions[0] if positions else -1

    occurrence_ids = {
        item.id
        for item in navigation.navigable
        if identity_key(item) == identity_key(node)
    }
    outgoing = []
    incoming = []
    seen_out: set[tuple[Any, ...]] = set()
    seen_in: set[tuple[Any, ...]] = set()
    for occurrence_id in occurrence_ids:
        for ref in result.references.get_references_from(occurrence_id):
            payload = ref.to_dict()
            marker = tuple(sorted(payload.items()))
            if marker not in seen_out:
                seen_out.add(marker)
                outgoing.append(payload)
        for ref in result.references.get_references_to(occurrence_id):
            payload = ref.to_dict()
            marker = tuple(sorted(payload.items()))
            if marker not in seen_in:
                seen_in.add(marker)
                incoming.append(payload)

    return envelope(
        Status.OK,
        source=prov.to_dict(),
        warnings=warnings,
        query={"node_id": node_id, "designation": designation},
        occurrences=len(matches),
        item={
            "id": node.id,
            "erules_id": getattr(node, "erules_id", "") or "",
            "node_type": node.type.value,
            "material_category": _material_category(node, key),
            "designation": getattr(node, "designation", "") or "",
            "title": getattr(node, "title", "") or "",
            "plain_text": plain_text(node),
            "html": render_html_fragment(node),
        },
        breadcrumb=navigation.breadcrumb_by_id.get(node.id, []),
        previous=_node_summary(navigation.navigable[position - 1], key) if position > 0 else None,
        next=(
            _node_summary(navigation.navigable[position + 1], key)
            if 0 <= position < len(navigation.navigable) - 1
            else None
        ),
        related=related,
        references={"outgoing": outgoing, "incoming": incoming},
        features=feature_flags(node),
    )


def get_asset(source: str, asset_name: str, version: str) -> dict[str, Any]:
    """Return one parser-known asset; *asset_name* is never treated as a path."""
    if not asset_name or "/" in asset_name or "\\" in asset_name or asset_name in {".", ".."}:
        raise ToolError(Status.ERROR, "Invalid asset name.", source=source)
    result, source_path = parse_source(source, version=version, auto_fetch=False)
    asset = result.assets.get(asset_name)
    if asset is None:
        raise ToolError(
            Status.NO_MATCH,
            f"Unknown asset: {asset_name}",
            source=source,
        )
    prov = provenance_for(source, source_path, result.document)
    return envelope(
        Status.OK,
        source=prov.to_dict(),
        warnings=prov.warnings,
        asset={
            "name": asset.deterministic_name,
            "mime_type": asset.content_type,
            "sha256": asset.sha256,
            "size": asset.size,
            "content_base64": base64.b64encode(asset.data).decode("ascii"),
        },
    )


def prepare_regulation(
    source: str,
    version: str,
    *,
    auto_fetch: bool = False,
) -> dict[str, Any]:
    """Verify, parse, cache, index and precompute navigation/relations."""
    from .navigation import build_navigation
    from .relations import build_relationship_map
    from .render.text import feature_flags
    from .search import ensure_index
    from .sources.inventory import sha256_file

    source_path = resolve_source_path(source, version=version, auto_fetch=auto_fetch)
    warnings: list[str] = []
    meta_path = source_path.with_name("meta.yaml")
    if meta_path.is_file():
        import yaml

        try:
            meta = yaml.safe_load(meta_path.read_text(encoding="utf-8")) or {}
            expected = (meta.get("integrity") or {}).get("sha256")
        except (OSError, yaml.YAMLError) as exc:
            raise ToolError(Status.ERROR, f"Metadata unreadable: {exc}", source=str(meta_path)) from exc
        actual = sha256_file(source_path)
        if not expected or expected != actual:
            status = Status.INTEGRITY_ERROR if expected else Status.ERROR
            raise ToolError(
                status,
                "Cached source integrity metadata is missing or does not match.",
                source=str(source_path),
                expected_sha256=expected,
                actual_sha256=actual,
            )
    else:
        warnings.append("provenance_metadata_missing")

    parsed, _ = parse_source(source, version=version, auto_fetch=False)
    key = document_key(source, source_path)
    db_path = ensure_index(source_path, document_key=key)
    navigation = build_navigation(parsed.document)
    relations = build_relationship_map(parsed.document, parsed.references)
    flags = [feature_flags(node) for node in navigation.navigable]
    prov = provenance_for(source, source_path, parsed.document)
    warnings.extend(item for item in prov.warnings if item not in warnings)
    return envelope(
        Status.OK,
        source=prov.to_dict(),
        warnings=warnings,
        preparation={
            "version_slug": prov.version_slug or version,
            "source_path": str(source_path),
            "search_index": str(db_path),
            "outline_nodes": _count_outline_nodes(navigation.outline),
            "navigable_topics": len(navigation.navigable),
            "relationship_materials": len(relations.targets),
            "tables": sum(1 for item in flags if item["has_table"]),
            "figures": sum(1 for item in flags if item["has_figure"]),
            "parser_warnings": len(parsed.warnings),
        },
    )


def _material_category(node: Any, document_id: str) -> str:
    from .model import AcceptableMeansOfComplianceNode, GuidanceNode, RegulationRequirement

    if isinstance(node, AcceptableMeansOfComplianceNode):
        return "amc"
    if isinstance(node, GuidanceNode):
        return "gm"
    if isinstance(node, RegulationRequirement):
        return "implementing_rule" if document_id in {"part-21", "uas-rules"} else "certification_specification"
    return ""


def _node_summary(node: Any, document_id: str) -> dict[str, Any]:
    return {
        "id": node.id,
        "erules_id": getattr(node, "erules_id", "") or "",
        "node_type": node.type.value,
        "material_category": _material_category(node, document_id),
        "designation": getattr(node, "designation", "") or "",
        "title": getattr(node, "title", "") or "",
    }


def _count_outline_nodes(nodes: list[dict[str, Any]]) -> int:
    return sum(1 + _count_outline_nodes(node["children"]) for node in nodes)


def fetch_regulation(
    doc_id: str,
    *,
    version: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    """Download a publication into the local cache. Requires network access."""
    from .sources import EasaDownloader, get_source

    try:
        entry = get_source(doc_id)
    except KeyError as exc:
        raise ToolError(
            Status.ERROR,
            f"Unknown document: {doc_id}. Run 'easa-erules list' to see the catalog.",
            source=doc_id,
        ) from exc

    from .noa import NOA_TYPE

    if entry.get("type") == NOA_TYPE:
        path = resolve_noa_path(doc_id, version=version, auto_fetch=True, force=force)
        prov = provenance_for(doc_id, path, None)
        return envelope(
            Status.OK,
            source=prov.to_dict(),
            warnings=prov.warnings,
            fetch={"document_id": entry["id"], "source_path": str(path), "from_cache": False},
        )

    _reject_if_not_convertible(doc_id)

    if str(entry.get("authority", "")).upper() == "FAA":
        path = _resolve_faa_path(doc_id, version=version, auto_fetch=True)
        prov = provenance_for(doc_id, path, None)
        return envelope(
            Status.OK,
            source=prov.to_dict(),
            warnings=prov.warnings,
            fetch={"document_id": entry["id"], "source_path": str(path), "from_cache": False},
        )

    try:
        with EasaDownloader() as downloader:
            result = downloader.fetch(doc_id, version=version, force=force)
    except Exception as exc:
        from .sources.downloader import CachedIntegrityError, PublisherChecksumError
        from .sources.resolver import FormatUnavailableError, VersionPinError

        if isinstance(exc, (CachedIntegrityError, PublisherChecksumError)):
            raise ToolError(Status.INTEGRITY_ERROR, str(exc), source=doc_id) from exc
        if isinstance(exc, FormatUnavailableError):
            raise _format_unavailable(exc, doc_id) from exc
        if isinstance(exc, VersionPinError):
            raise ToolError(Status.ERROR, str(exc), source=doc_id) from exc
        if isinstance(exc, LookupError):
            raise ToolError(Status.SOURCE_DRIFT, str(exc), source=doc_id) from exc
        raise ToolError(Status.FETCH_FAILED, f"Fetch failed: {exc}", source=doc_id) from exc

    _verify_resolved_integrity(result.source_path)
    prov = provenance_for(doc_id, result.source_path, None)
    return envelope(
        Status.OK,
        source=prov.to_dict(),
        warnings=prov.warnings,
        fetch=result.to_dict(),
    )


def extract_rule(
    source: str,
    rule: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
    content_offset: int = 0,
    max_chars: int | None = None,
) -> dict[str, Any]:
    """Single rule, AMC or GM by designation (or by node id from a search hit).

    *max_chars* caps the serialized size of the returned ``content`` blocks.
    A long AMC (60 000 characters of JSON in the UAS rules) is larger than
    agent hosts accept as one tool result; it then comes in pages, each
    whole blocks, with ``content_page.next_offset`` to continue from.
    """
    from .render import render_json

    result, source_path = parse_source(source, version=version, auto_fetch=auto_fetch)
    prov = provenance_for(source, source_path, result.document)
    matches = find_rules(result.document, rule)

    warnings = list(prov.warnings)
    if len(matches) > 1:
        # The publisher prints this item under each rule it covers. One body is
        # returned; the count says how many times it appears so an agent does
        # not mistake the pick for the whole picture.
        warnings.append("repeated_in_source")

    rendered = render_json(matches[0]) if matches else None
    page: dict[str, Any] = {}
    if isinstance(rendered, dict) and isinstance(rendered.get("content"), list):
        rendered["content"], page = _content_page(rendered["content"], content_offset, max_chars)
        if page.get("next_offset") is not None:
            warnings.append("content_truncated")

    status = Status.OK if matches else Status.NO_MATCH
    return envelope(
        status,
        source=prov.to_dict(),
        warnings=warnings,
        query=rule,
        occurrences=len(matches),
        rule=rendered,
        **({"content_page": page} if page else {}),
    )


def _content_page(
    blocks: list[Any], offset: int, max_chars: int | None
) -> tuple[list[Any], dict[str, Any]]:
    """Slice whole content blocks to fit *max_chars* of JSON.

    Returns the blocks and a page description, or ``{}`` when everything fits
    from the start (the common case keeps the plain shape). At least one
    block is always returned so paging cannot stall on a single large table.
    """
    import json

    total = len(blocks)
    offset = max(0, min(int(offset or 0), total))
    if offset == 0 and max_chars is None:
        return blocks, {}
    taken: list[Any] = []
    used = 0
    for block in blocks[offset:]:
        size = len(json.dumps(block, ensure_ascii=False))
        if taken and max_chars is not None and used + size > max_chars:
            break
        taken.append(block)
        used += size
    end = offset + len(taken)
    if offset == 0 and end == total:
        return blocks, {}
    return taken, {
        "offset": offset,
        "returned": len(taken),
        "total": total,
        "next_offset": end if end < total else None,
    }


def rule_references(
    source: str,
    rule: str,
    *,
    version: str | None = None,
    auto_fetch: bool = False,
) -> dict[str, Any]:
    """Outgoing and incoming cross-references for a rule."""
    from .model.graph import lookup_refs

    result, source_path = parse_source(source, version=version, auto_fetch=auto_fetch)
    prov = provenance_for(source, source_path, result.document)
    node = lookup_refs(result.document, rule)

    status = Status.OK if node is not None else Status.NO_MATCH
    return envelope(
        status,
        source=prov.to_dict(),
        warnings=prov.warnings,
        query=rule,
        refs=node.to_dict() if node is not None else None,
    )


#: Changes listed when the caller does not ask for specific ones.
DIFF_DEFAULT_CHANGES = ("added", "removed", "changed")
_DIFF_CHANGES = {"added", "removed", "changed", "unchanged"}


def diff_regulation(
    source: str,
    from_version: str,
    to_version: str | None = None,
    *,
    rule: str | None = None,
    changes: list[str] | None = None,
    limit: int | None = None,
    offset: int = 0,
    auto_fetch: bool = False,
) -> dict[str, Any]:
    """What changed between two versions of one publication.

    Without *rule*: every topic that was added, removed or changed (pick with
    *changes*), designations only, plus counts over the whole document. With
    *rule*: that one topic, paired across both versions, with its changed
    blocks. *limit*/*offset* page the topic list, or with *rule* the block
    changes. *to_version* defaults to the latest cached version.
    """
    from .diff import compare_documents, find_entries, summarize

    wanted = list(changes) if changes else list(DIFF_DEFAULT_CHANGES)
    unknown = sorted(set(wanted) - _DIFF_CHANGES)
    if unknown:
        raise ToolError(
            Status.ERROR,
            f"Unknown change kind(s): {', '.join(unknown)}. "
            f"Use: {', '.join(sorted(_DIFF_CHANGES))}.",
            source=source,
        )
    if limit is not None and limit < 1:
        raise ToolError(Status.ERROR, "limit must be at least 1.", source=source)
    offset = max(0, int(offset or 0))

    from .sources.registry import resolve_source_id

    try:
        resolve_source_id(source)
    except KeyError:
        # A file path names one version; --from/--to would be ignored.
        if Path(source).exists():
            raise ToolError(
                Status.ERROR,
                "diff compares two cached versions of a catalog publication: pass "
                "its id (see 'easa-erules list'), not a file path.",
                source=source,
            ) from None
        raise ToolError(
            Status.ERROR,
            f"Unknown source: {source}. Run 'easa-erules list' to see the catalog.",
            source=source,
        ) from None

    if to_version is None:
        cached = list_cached_versions(source)["versions"]
        if cached and not any(v.get("is_latest_pointer") for v in cached):
            # Every version was fetched pinned, so none is "the latest";
            # resolving would report the regulation as not cached at all.
            raise ToolError(
                Status.ERROR,
                "No cached version is marked latest; pass the newer version "
                "explicitly (--to). Cached: "
                + ", ".join(v["version_slug"] for v in cached),
                source=source,
            )

    old_result, old_path = parse_source(source, version=from_version, auto_fetch=auto_fetch)
    new_result, new_path = parse_source(source, version=to_version, auto_fetch=auto_fetch)
    old_prov = provenance_for(source, old_path, old_result.document)
    new_prov = provenance_for(source, new_path, new_result.document)
    old_sha, new_sha = old_prov.to_dict().get("sha256"), new_prov.to_dict().get("sha256")
    if old_path.resolve() == new_path.resolve() or (old_sha and old_sha == new_sha):
        # Also two slugs holding the same download, and "--to" left at the
        # latest when the latest is the --from version.
        raise ToolError(
            Status.ERROR,
            "Both sides are the same publication (identical source bytes); "
            "pass two different versions. 'easa-erules versions <id>' lists them.",
            source=source,
            from_version=old_prov.to_dict().get("version_slug"),
            to_version=new_prov.to_dict().get("version_slug"),
            sha256=old_sha,
        )
    warnings = list(dict.fromkeys([*old_prov.warnings, *new_prov.warnings]))
    sources = {"from": old_prov.to_dict(), "to": new_prov.to_dict()}

    entries = compare_documents(old_result, new_result)
    summary = summarize(entries)

    def page_of(items: list[Any]) -> tuple[list[Any], dict[str, Any]]:
        end = len(items) if limit is None else offset + limit
        taken = items[offset:end]
        return taken, {
            "offset": offset,
            "returned": len(taken),
            "total": len(items),
            "next_offset": end if end < len(items) else None,
        }

    if rule:
        found = find_entries(
            entries,
            find_rules(old_result.document, rule),
            find_rules(new_result.document, rule),
        )
        entry = found[0] if found else None
        extra: dict[str, Any] = {}
        if len(found) > 1:
            # Several topics share this designation; the first is shown and
            # the others are named so the caller can ask by id.
            warnings.append("ambiguous_rule")
            extra["candidates"] = [e.summary() for e in found]
        if entry is None:
            return envelope(
                Status.NO_MATCH,
                source=sources,
                warnings=warnings,
                query=rule,
                summary=summary,
                topic=None,
            )
        ops, page = page_of(entry.ops)
        if page["next_offset"] is not None:
            warnings.append("content_truncated")
        return envelope(
            Status.OK,
            source=sources,
            warnings=warnings,
            query=rule,
            summary=summary,
            topic={**entry.summary(), "blocks": ops},
            page=page,
            **extra,
        )

    listed = [entry.summary() for entry in entries if entry.change in wanted]
    topics, page = page_of(listed)
    return envelope(
        Status.OK,
        source=sources,
        warnings=warnings,
        changes=wanted,
        summary=summary,
        topics=topics,
        page=page,
    )


def query_regulation(
    source: str,
    text: str = "",
    *,
    version: str | None = None,
    limit: int = 20,
    offset: int = 0,
    material_categories: list[str] | None = None,
    structure_kinds: list[str] | None = None,
    within_node_id: str | None = None,
    has_table: bool | None = None,
    has_figure: bool | None = None,
    fields: list[str] | None = None,
    include_facets: bool = True,
    rebuild: bool = False,
    auto_fetch: bool = False,
) -> dict[str, Any]:
    """Full-text search over one publication using the local FTS5 index."""
    from .search import ensure_index
    from .search import search as run_search

    source_path = resolve_source_path(source, version=version, auto_fetch=auto_fetch)
    key = document_key(source, source_path)

    try:
        db_path = ensure_index(source_path, document_key=key, force=rebuild)
    except ToolError:
        raise
    except sqlite3.Error as exc:
        raise ToolError(
            Status.INDEX_MISSING,
            f"Search index is unusable: {exc}. Retry with --rebuild.",
            source=str(source_path),
        ) from exc
    except Exception as exc:
        # The index is built by parsing the source, so a failure here is a
        # parse failure — reporting it as a missing index would send an agent
        # off to rebuild something that was never the problem.
        raise ToolError(
            Status.PARSE_ERROR,
            f"Source could not be indexed: {exc}",
            source=str(source_path),
        ) from exc

    result = run_search(
        db_path,
        text,
        limit=limit,
        offset=offset,
        document_key=key,
        material_categories=material_categories,
        structure_kinds=structure_kinds,
        within_node_id=within_node_id,
        has_table=has_table,
        has_figure=has_figure,
        fields=fields,
        include_facets=include_facets,
    )
    prov = provenance_for(source, source_path, None)
    status = Status.OK if result.hits else Status.NO_MATCH
    return envelope(
        status,
        source=prov.to_dict(),
        warnings=prov.warnings,
        **result.to_dict(),
    )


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
    """Where EASA text cites an industry standard (ASTM); see :mod:`.standards`."""
    from .standards import find_standards as _find

    return _find(
        standard,
        regulation=regulation,
        version=version,
        rule=rule,
        edition=edition,
        limit=limit,
        offset=offset,
        auto_fetch=auto_fetch,
        compare=compare,
    )
