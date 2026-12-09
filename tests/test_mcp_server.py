"""The MCP server must return exactly what the CLI returns."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import pytest

from easa_erules import api

mcp = pytest.importorskip("mcp", reason="MCP server needs the optional 'mcp' extra")

FIXTURE = Path("tests/fixtures/cs-vla-sample.xml")

EXPECTED_TOOLS = {
    "check_regulation_version",
    "document_outline",
    "list_regulations",
    "list_cached_versions",
    "list_remote_versions",
    "regulation_info",
    "extract_rule",
    "get_asset",
    "get_rule_context",
    "query_regulation",
    "rule_references",
    "fetch_regulation",
    "diff_regulation",
    "find_standards",
}


@pytest.fixture(scope="module")
def server() -> Any:
    from easa_erules.mcp_server import _build_server

    return _build_server()


def _call(server: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
    result = asyncio.run(server.call_tool(name, args))
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


def test_exposes_the_agent_operations(server: Any):
    tools = asyncio.run(server.list_tools())
    assert EXPECTED_TOOLS <= {t.name for t in tools}
    for tool in tools:
        assert tool.description, f"{tool.name} has no description"


def test_instructions_carry_the_scope_guardrail(server: Any):
    from easa_erules.mcp_server import INSTRUCTIONS

    text = " ".join(INSTRUCTIONS.split())
    assert "NOT a source for the FAA certification basis" in text
    assert "is NOT evidence that a requirement does not exist" in text
    assert "amendment" in text
    assert "Do not guess paragraph numbers from memory" in text
    assert "Do not fill in requirement text" in text
    assert "this does not prove absence" in text
    assert "numbers known from another code" in text


def test_extract_matches_the_library_result(server: Any):
    via_mcp = _call(server, "extract_rule", {"regulation": str(FIXTURE), "rule": "CS-VLA.303"})
    direct = api.extract_rule(str(FIXTURE), "CS-VLA.303")
    assert via_mcp == direct
    assert via_mcp["status"] == "ok"
    assert via_mcp["source"]["sha256"]


def test_no_match_comes_back_as_a_payload_not_an_error(server: Any):
    payload = _call(server, "extract_rule", {"regulation": str(FIXTURE), "rule": "CS-VLA.99999"})
    assert payload["status"] == "no_match"
    assert payload["rule"] is None


def test_typed_failure_comes_back_as_a_payload(server: Any):
    payload = _call(server, "extract_rule", {"regulation": "not-a-regulation", "rule": "X"})
    assert payload["status"] == "error"
    assert "error" in payload


def test_catalog_lists_both_authorities(server: Any):
    payload = _call(server, "list_regulations", {})
    authorities = {r["authority"] for r in payload["regulations"]}
    assert {"EASA", "FAA"} <= authorities


def test_rule_context_matches_library_result(server: Any):
    args = {
        "regulation": str(FIXTURE),
        "version": "fixture",
        "designation": "CS-VLA.303",
    }
    via_mcp = _call(server, "get_rule_context", args)
    direct = api.get_rule_context(
        str(FIXTURE), version="fixture", designation="CS-VLA.303"
    )
    assert via_mcp == direct


def test_diff_matches_the_library_result(
    server: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import hashlib

    import yaml

    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    api.clear_memory_cache()
    base = FIXTURE.read_bytes()
    for slug, data in (("amendment-1", base), ("amendment-2", base.replace(b"1.5", b"2.0"))):
        directory = tmp_path / "cs-vla" / "versions" / slug
        directory.mkdir(parents=True)
        (directory / "source.xml").write_bytes(data)
        (directory / "meta.yaml").write_text(
            yaml.safe_dump(
                {
                    "document": "cs-vla",
                    "version": {"label": slug, "slug": slug},
                    "integrity": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
                }
            ),
            encoding="utf-8",
        )
    args = {"regulation": "cs-vla", "from_version": "amendment-1", "to_version": "amendment-2"}
    via_mcp = _call(server, "diff_regulation", args)
    direct = api.diff_regulation("cs-vla", "amendment-1", "amendment-2", limit=100)
    api.clear_memory_cache()
    assert via_mcp == direct
    assert via_mcp["summary"]["changed"] == 1


def test_standards_match_the_library_result(
    server: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    import hashlib

    import yaml

    monkeypatch.setenv("EASA_ERULES_CACHE", str(tmp_path))
    api.clear_memory_cache()
    data = FIXTURE.read_bytes().replace(
        b"</w:body>",
        b"<erules:topic><erules:id>CS-VLA.310</erules:id>"
        b"<erules:title>CS-VLA.310 Example</erules:title>"
        b"<w:p><w:r><w:t>See ASTM F2245-12d.</w:t></w:r></w:p></erules:topic></w:body>",
    )
    directory = tmp_path / "cs-vla" / "versions" / "amendment-1"
    directory.mkdir(parents=True)
    (directory / "source.xml").write_bytes(data)
    (directory / "meta.yaml").write_text(
        yaml.safe_dump(
            {
                "document": "cs-vla",
                "version": {"label": "amendment-1", "slug": "amendment-1"},
                "integrity": {"sha256": hashlib.sha256(data).hexdigest(), "size": len(data)},
            }
        ),
        encoding="utf-8",
    )
    args = {"standard": "F2245", "regulation": "cs-vla", "version": "amendment-1"}
    via_mcp = _call(server, "find_standards", args)
    direct = api.find_standards("F2245", regulation="cs-vla", version="amendment-1")
    api.clear_memory_cache()
    assert via_mcp == direct
    assert via_mcp["total"] == 1


def test_instructions_keep_standards_to_what_easa_prints():
    from easa_erules.mcp_server import INSTRUCTIONS

    text = " ".join(INSTRUCTIONS.split())
    assert "Do not describe what a standard contains" in text
    # A CS paragraph and a 14 CFR section sharing a standard are not equivalent.
    assert 'say "shared standard", never that they are equivalent' in text


def test_standards_tool_can_be_switched_off(monkeypatch: pytest.MonkeyPatch):
    from easa_erules.mcp_server import _build_server
    from easa_erules.standards import DISABLE_ENV

    monkeypatch.setenv(DISABLE_ENV, "1")
    names = {t.name for t in asyncio.run(_build_server().list_tools())}
    assert "find_standards" not in names
    assert "rule_references" in names
