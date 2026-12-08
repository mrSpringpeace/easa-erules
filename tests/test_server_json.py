"""server.json (MCP Registry metadata) stays in step with the package.

The registry rejects a publish when the README marker does not match the
server name, and clients install the exact version pinned here, so a release
that forgets to bump server.json would point MCP hosts at the old package.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from typer.testing import CliRunner

from easa_erules import __version__
from easa_erules.cli import app

ROOT = Path(__file__).resolve().parent.parent
SERVER = json.loads((ROOT / "server.json").read_text(encoding="utf-8"))


def test_versions_match_the_package():
    assert SERVER["version"] == __version__
    (package,) = SERVER["packages"]
    assert package["identifier"] == "easa-erules"
    assert package["version"] == __version__
    pinned = [a["value"] for a in package["runtimeArguments"] if a.get("name") == "--from"]
    assert pinned == [f"easa-erules[mcp]=={__version__}"]


def test_readme_carries_the_ownership_marker():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    markers = re.findall(r"mcp-name:\s*(\S+?)\s*(?:-->|$)", readme, re.MULTILINE)
    assert markers == [SERVER["name"]]


def test_registry_field_limits():
    assert len(SERVER["description"]) <= 100
    assert len(SERVER["title"]) <= 100


def test_cli_exposes_the_command_the_registry_runs():
    (package,) = SERVER["packages"]
    args = [a["value"] for a in package["packageArguments"]]
    assert args == ["mcp"]
    result = CliRunner().invoke(app, ["--help"])
    assert result.exit_code == 0
    assert re.search(r"\bmcp\b", result.output)
