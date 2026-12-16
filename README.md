# easa-erules

[![CI](https://github.com/mrSpringpeace/easa-erules/actions/workflows/ci.yml/badge.svg)](https://github.com/mrSpringpeace/easa-erules/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/easa-erules.svg)](https://pypi.org/project/easa-erules/)
[![Python versions](https://img.shields.io/pypi/pyversions/easa-erules.svg)](https://pypi.org/project/easa-erules/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![GitHub release](https://img.shields.io/github/v/release/mrSpringpeace/easa-erules)](https://github.com/mrSpringpeace/easa-erules/releases)
[![Discord](https://img.shields.io/badge/Discord-join%20the%20server-5865F2?logo=discord&logoColor=white)](https://discord.gg/qHYEwrkfWm)

**Deterministic, local toolkit for EASA Easy Access Rules — built for LLM agents.**

Turns the official EAR XML exports (CS-*, AMC, GM) into structured data an
agent can quote from. An experimental FAA branch serves 14 CFR through the
public eCFR API using the same interface.

- fetch a regulation, or a pinned version, into a local cache
- parse into a **canonical Regulation AST** (Flat OPC / OOXML, or eCFR XML)
- export **Markdown**, **JSON** and **HTML**
- **extract** one rule, **query** with SQLite FTS5, walk **cross-references**
- **validate** conversions so nothing is dropped silently

Regulatory text is **never rewritten by an LLM during conversion**. Conversion
is deterministic; models reason on tool output, not on recall.

Every machine-readable result states which publication and amendment it came
from, and distinguishes "searched, found nothing" from "never looked" — the
usual way an agent pipeline goes quietly wrong.

---

## Install

Requires **Python ≥ 3.11**.

```bash
# PyPI (recommended for users)
pip install easa-erules

# or with uv
uv pip install easa-erules
```

From source / development:

```bash
git clone https://github.com/mrSpringpeace/easa-erules.git
cd easa-erules
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
# or: pip install -e ".[dev]"
```

Pinned git tag (if PyPI is unavailable):

```bash
pip install "git+https://github.com/mrSpringpeace/easa-erules.git@v0.10.1"
```

Optional MCP server (for agent hosts that speak MCP rather than shell):

```bash
pip install "easa-erules[mcp]"

# register it with Claude Code
claude mcp add easa-erules -- easa-erules-mcp

# or run it without installing (uv)
uvx --from "easa-erules[mcp]" easa-erules mcp
```

Entry points: `easa-erules`, `easa-erules-mcp` (also `easa-erules mcp`).
The server is listed in the [MCP Registry](https://registry.modelcontextprotocol.io)
as `io.github.mrSpringpeace/easa-erules`; its metadata is in [`server.json`](server.json).

<!-- mcp-name: io.github.mrSpringpeace/easa-erules -->


> **Disclaimer:** Unofficial toolkit, not endorsed by EASA or the FAA. Always
> verify critical interpretations against the official publication. The MIT
> licence covers this software only — see [`NOTICE`](NOTICE) for the attribution
> and licensing of regulatory text.

---

## Quick start

```bash
# Catalog
easa-erules list
easa-erules info vla

# Download latest XML into the cache
easa-erules fetch cs-vla
easa-erules fetch cs-vla --version "Amendment 1"
easa-erules versions cs-vla --verify
easa-erules versions cs-vla --remote
easa-erules outline cs-vla --version amendment-1 --json

# Inspect / convert / extract / search / refs
easa-erules inspect cs-vla
easa-erules convert cs-vla -o ./out --split
easa-erules convert ./local.xml -o ./out --format html
easa-erules extract cs-vla CS-VLA.303 --format json
easa-erules query cs-vla "factor of safety" --material certification_specification --json
easa-erules refs cs-vla CS-VLA.303 --json
easa-erules refs cs-lsa "ASTM F2245" --json   # which topics cite a standard
easa-erules standards F2746                    # ...in every cached EASA publication
easa-erules standards --doc cs-23 --rule "CS 23.2140"   # standards of a rule and its AMC
easa-erules standards F2746 --doc faa-lsa-standards     # editions the FAA accepts (MOSAIC)
easa-erules standards --doc cs-lsa --compare            # CS-LSA's standards and where the FAA lists them
easa-erules diff cs-23 --from amendment-5 --to amendment-6   # what changed
easa-erules diff cs-23 --from amendment-5 --rule CS-23.2010 --json
easa-erules validate ./out

# FAA parts work the same way (experimental)
easa-erules fetch far-23
easa-erules extract far-23 "14 CFR 23.2005" --format json
```

Local path **or** registry id/alias is accepted for most commands. Use `--fetch` on convert/extract/query when the id is not cached yet.

### Output contract

Every `--json` result carries the same envelope, so an agent can branch on it
without guessing:

```json
{
  "schema_version": "1.3",
  "status": "ok",
  "source": {"regulation_id": "cs-vla", "amendment": "Amendment 1", "sha256": "…"},
  "warnings": [],
  "rule": { "…": "…" }
}
```

`extract` returns a rule, AMC or GM in one shape: `type`, `rule`
(designation), `title`, `metadata`, `content` (the text as AST nodes; each
paragraph carries its plain `text`), `references` (cross-references
written in that text; `reference_type` is `internal`, or `standard` for an
ASTM citation, which is never `resolved`) and `footnotes` (`marker` as it appears in the text,
e.g. `[^1]`, and the footnote `text`). Word equations appear as one line of
text, e.g. `n=1+(ρ_0Va)/(Mg/S)`.

The `rule` argument may also be the `id` of a search hit: annex parts and
attachments without a designation (the class C0–C6 requirements of
Regulation (EU) 2019/945 in the UAS rules) are searchable topics of their
own. Over MCP, `extract_rule` returns at most `max_chars` (default 30 000)
characters of `content`; a longer item comes in pages of whole blocks, with
`content_page.next_offset` to pass as `content_offset` and the warning
`content_truncated` until the last page.

| `status` | exit | Meaning |
|----------|------|---------|
| `ok` | 0 | Succeeded, results present |
| `no_match` | 0 | Searched, nothing matched |
| `not_cached` | 3 | Not downloaded — run `fetch` or pass `--fetch` |
| `index_missing` | 4 | Search index damaged — retry with `--rebuild` |
| `fetch_failed` | 5 | Download failed |
| `source_drift` | 6 | Landing page no longer matches the catalog entry |
| `parse_error` | 7 | Source could not be parsed |
| `integrity_error` | 8 | Cached bytes do not match the stored SHA-256 |
| `format_unavailable` | 9 | EASA publishes that amendment, but not as XML (e.g. CS-23 Amdt 4, PDF only) |
| `error` | 1 | Unknown id, unknown or ambiguous version, bad path, everything else |

`no_match` is **not** evidence that a requirement does not exist. Amendment and
issue are never silently `null`: when they cannot be established the field reads
`unknown` and a warning says so.

### Cache layout

```text
~/.cache/easa-erules/          # override: EASA_ERULES_CACHE
  cs-vla/
    source.xml                 # latest convenience copy
    meta.yaml
    search.sqlite              # index for queries without a pinned version
    versions/<slug>/
      source.xml
      meta.yaml                # sha256, download_url, retrieved_at, …
      search.sqlite            # schema v2; index for queries pinned to this version
      original.zip
```

### Split convert output

```text
out/
├── index.md
├── metadata.yaml
├── document.json
├── conversion-report.json
├── rules/
│   └── cs-vla-303.md
└── assets/
    └── cs-vla-303-fig-01.png
```

---

## CLI reference

| Command | Purpose |
|---------|---------|
| `list` | Built-in regulation catalog |
| `info` | Metadata + cache presence for an id/alias |
| `fetch` | Resolve landing page → download XML → cache + integrity |
| `versions` | Local/remote amendments, integrity/freshness, safe deletion |
| `outline` | Lightweight ordered navigation tree for a pinned version |
| `inspect` | Structure stats, warnings, unknown elements |
| `convert` | Markdown / JSON / HTML (`--split`, `--format`) |
| `extract` | Single rule (JSON preferred for agents) |
| `query` | Paginated/filterable FTS5 search and filter-only browse |
| `refs` | Outgoing / incoming cross-reference graph |
| `diff` | Topics added, removed and changed between two cached versions |
| `standards` | Where EASA cites an industry standard (ASTM), with the edition it names |
| `validate` | Check a conversion output directory |

Design principles, adapters and the full output contract: [`docs/MANUAL.md`](docs/MANUAL.md).

---

## Architecture

```text
EASA landing page ──fetch──► cache (XML + meta + sha256)
eCFR API          ──fetch──►      │
                                  │
Local XML/DOCX ───────────────────┤
                                  ▼
                     OpcPackage / eCFR XML
                              ▼
              EasaDocumentParser | FaaEcfrAdapter
                              ▼
                     Regulation AST ──normalize──►
                              ▼
              ┌───────────────┼───────────────┐
              ▼               ▼               ▼
          Markdown          JSON            HTML
              │
              ├── SQLite FTS5 (query)
              ├── Reference graph (refs)
              └── Validation / conversion-report.json
```

---

## Built-in sources

**EASA** — `sources/easa.yaml`, keyed on stable landing pages rather than
fragile direct URLs:

`cs-vla`, `cs-lsa`, `cs-22`, `cs-23`, `cs-25`, `cs-27`, `cs-29`, `cs-e`, `cs-etso`, `part-21`, `uas-rules`, `continuing-airworthiness`, `air-ops`, `aircrew`

Versions come from EASA's
[`publication-history.xml`](https://www.easa.europa.eu/gcs/files/publication-history.xml),
which lists every past generation with an MD5 that `fetch` verifies; the
landing page is a reported fallback.

`cs-p` is catalogued but **PDF-only** — EASA publishes no XML export for it,
so commands fail with an explanation instead of a confusing parse error.
`cs-etso` converts from Amendment 17 (2026-10-15); earlier amendments are PDF
only. Items are addressed by their ETSO number as printed:
`extract cs-etso ETSO-2C521`, `extract cs-etso "Appendix 1 to ETSO-C6e"`.
Subpart A has no numbered paragraphs, so there is no `CS-ETSO.1`.

**FAA — experimental** — `sources/faa.yaml`, served by the public eCFR API:

`far-21`, `far-23`, `far-25`, `far-27`, `far-43`, `far-91`

This branch is a prototype: it mirrors regulation text only, its shape may
change, and it is **not** a source for the FAA certification basis. EASA is
where this project is maintained.

A weekly workflow resolves, downloads and parses every entry, and reports drift
without failing the build:

```bash
python scripts/catalog_health.py --deep
```

---

## For LLM agents

Two integration routes, same results:

- **Shell** — the thin skills under `skills/` (generic / Codex / Claude Code / OpenCode)
- **MCP** — `easa-erules-mcp`, exposing the catalog/version inventory,
  outline, filtered search, rule context, assets and legacy operations

**Cookbook:** [`examples/agent-cookbook.md`](examples/agent-cookbook.md)  
**Full manual:** [`docs/MANUAL.md`](docs/MANUAL.md)

Rules of engagement:

1. Prefer `query` / `extract` / `refs` with `--json` over stuffing full regulations into context.
2. Never hand-write or "fix" regulatory text from model memory.
3. After bulk `convert`, run `validate`.
4. Ground answers only on tool output, and cite the `designation` + `amendment` from the `source` block.
5. This is an **EASA** source. It is not a source for the FAA certification
   basis — the FAA branch mirrors eCFR text only, with no Advisory Circulars or
   policy material.

---

## Development

```bash
pytest                                        # offline; real-sample tests skip
python tests/real_samples/fetch_samples.py    # pull the pinned publications
pytest -m real_sample -v
EASA_ERULES_LIVE=1 pytest -k live -v          # network smokes

ruff check src tests scripts
```

- Unit fixtures: `tests/fixtures/`
- Golden renders: `tests/golden/`
- Real documents: pinned, **not committed** — see `tests/real_samples/README.md`
  and [`docs/LEGAL-REVIEW.md`](docs/LEGAL-REVIEW.md)

**Development state:** [`docs/STATUS.md`](docs/STATUS.md)

---

## Design principles

- **Deterministic conversion** — same source + parser version → same AST/ids/exports  
- **No silent content loss** — unknown elements and failed structures are reported  
- **AST in the middle** — no direct XML → Markdown hacks  
- **Agent-first CLI** — versioned, self-describing JSON for extract/query/refs
- **Explicit over empty** — a result never leaves an agent guessing why it is empty

---

## Community

Questions, ideas or feedback? Join the [Discord server](https://discord.gg/qHYEwrkfWm).

---

## License

MIT for the software — see [`LICENSE`](LICENSE).

The MIT grant does **not** extend to regulatory text retrieved through this
tool. EASA Easy Access Rules are reproduced with acknowledgement per
[EASA's copyright policy](https://www.easa.europa.eu/copyright-disclaimer);
14 CFR is US Government work in the public domain. See [`NOTICE`](NOTICE).
