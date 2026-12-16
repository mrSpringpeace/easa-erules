# Agent cookbook — end-to-end `easa-erules` workflows

Short recipes for LLM agents and humans. Prefer **JSON** outputs. Never invent regulatory text.

For full CLI and architecture details see [`docs/MANUAL.md`](../docs/MANUAL.md).

## 0. Install once

```bash
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
# or: pip install -e ".[dev]"
```

## 1. Discover and fetch

```bash
easa-erules list
easa-erules info cs-vla
easa-erules fetch cs-vla
easa-erules fetch cs-vla --version "Amendment 1"
```

Use registry **id** or **alias** (`vla`, `csvla`, `CS23`, …). Cache lives under `~/.cache/easa-erules/` (override with `EASA_ERULES_CACHE`).

## 2. Answer a factual question about a known rule

```bash
easa-erules extract cs-vla CS-VLA.1 --format json
easa-erules extract cs-vla CS-VLA.303 --format json
easa-erules extract cs-23 CS-23.2000 --format json
```

Designations on real EAR packages look like:

| Kind | Examples |
|------|----------|
| CS (letter code) | `CS-VLA.1`, `CS-VLA.303` |
| CS (numeric part) | `CS-23.2000`, `CS-23.2100` |
| AMC | `AMC VLA 1`, `AMC VLA 21(c)`, `AMC1 CS-23.2000` |
| GM | `GM1 CS-23.2010` |

## 3. Search when the rule id is unknown

```bash
easa-erules query cs-vla "factor of safety" --json
easa-erules query cs-23 "stall speed" --json
easa-erules query cs-vla "centre of gravity" --json --rebuild
```

SQLite FTS5 index is built on first query and invalidated when the source SHA or parser version changes.

## 4. Follow cross-references

```bash
easa-erules refs cs-vla CS-VLA.303 --json
easa-erules refs cs-23 CS-23.2010 --json
```

Use outgoing refs to pull related AMC/GM, then `extract` each target.

## 4b. What changed between two amendments

```bash
easa-erules versions cs-23 --json                     # which versions are cached
easa-erules diff cs-23 --from amendment-5 --to amendment-6 --json
easa-erules diff cs-23 --from amendment-5 --to amendment-6 --rule "AMC1 CS-23.2130" --json
```

Start from the topic list, skip `formatting_changed` and `stamps_only` when
only the wording matters, then ask for each topic of interest with `--rule`.
Cite both sides: `source.from` and `source.to`. A designation can change while
the item stays the same (`renamed`): `--rule` finds it under either name.

## 4c. Which industry standards EASA cites

```bash
easa-erules standards F2746 --json                          # every cached EASA publication
easa-erules standards --doc cs-23 --json                    # every standard CS-23 cites
easa-erules standards --doc cs-23 --rule "CS 23.2140" --json   # a rule and its AMC/GM
```

Each citation gives the citing topic, the standard, the `edition` and the
`title` only as EASA prints them (`null` otherwise). Report exactly that, with
the group's `source`. Say nothing about what the standard contains; for the
EASA wording around the citation, `extract` the topic. Read `not_searched`
before saying a standard is cited nowhere else.

What the FAA accepts for light-sport category aircraft (MOSAIC) is a separate
source, the FAA's Federal Register notice:

```bash
easa-erules fetch faa-lsa-standards
easa-erules standards F2746 --doc faa-lsa-standards --json      # categories, editions, sections
easa-erules standards --doc faa-lsa-standards --rule "§ 22.110" --json
```

Quote the FAA `notes` attached to an entry: one can add a standard to a
section or remove one for a single aircraft category.

The interface between the two: `--compare` (MCP `compare: true`) puts the
other side next to a result, joined by standard number.

```bash
easa-erules standards --doc cs-23 --rule "CS 23.2220" --compare --json
easa-erules standards --doc faa-lsa-standards --rule "§ 22.110" --compare --json
```

Report such a link as a *shared standard*: "AMC1 CS-23.2220 cites ASTM
F3331-18; the FAA lists F3331-18 (2023) for § 22.110 (airplanes)". Never as
"CS 23.2220 is equivalent to § 22.110", and never say whether the two editions
are the same.

## 5. Bulk convert for offline reading

```bash
easa-erules convert cs-vla -o ./out/cs-vla --split
easa-erules convert cs-23 -o ./out/cs-23 --format html
easa-erules validate ./out/cs-vla
```

Split layout:

```text
out/cs-vla/
├── index.md
├── metadata.yaml
├── document.json
├── conversion-report.json
├── rules/
│   └── …
└── assets/
```

## 6. Inspect before trusting a new package

```bash
easa-erules inspect cs-vla
easa-erules inspect ./local-export.xml
```

Check topic counts, warnings, and unknown elements. Real packages should show **zero duplicate ERulesIds** after designation/metadata polish.

## 6b. Read the envelope before reading the payload

Every `--json` result starts with the same four fields:

```bash
easa-erules extract cs-vla CS-VLA.303 --format json | jq '{status, amendment: .source.amendment, warnings}'
```

```json
{"status": "ok", "amendment": "Amendment 1", "warnings": []}
```

Branch on `status`, not on whether the payload looks empty:

```bash
easa-erules query cs-vla "zero lift drag" --json > out.json
case "$(jq -r .status out.json)" in
  ok)          jq -r '.hits[].designation' out.json ;;
  no_match)    echo "nothing matched — check the regulation and amendment first" ;;
  not_cached)  easa-erules fetch cs-vla ;;
esac
```

Exit codes carry the same information for shell-driven agents: `ok`/`no_match` 0,
`not_cached` 3, `index_missing` 4, `fetch_failed` 5, `source_drift` 6,
`parse_error` 7, `integrity_error` 8, `format_unavailable` 9, `error` 1.

**`no_match` is not proof of absence.** It means this document, at this
amendment, with these terms, returned nothing.

Never quote a requirement without `source.designation` and `source.amendment`.
If `warnings` contains `amendment_not_determined`, say that the provenance is
incomplete rather than presenting the quote as pinned.

## 7. Typical agent loop

```text
list / info → fetch (if needed) → query → extract → refs → (optional convert+validate)
```

Rules of engagement:

1. Ground answers only on tool output.
2. Prefer `query` / `extract` / `refs` with `--json` over stuffing full regulations into context.
3. After bulk `convert`, run `validate`.
4. If designation lookup fails, re-query with a shorter phrase or list nearby hits.

## 8. Live / large-package smoke (optional)

```bash
EASA_ERULES_LIVE=1 pytest tests/test_real_samples.py -k live -v
# or manually:
easa-erules fetch cs-25
easa-erules inspect cs-25
```

GitHub Actions: workflow **Live EASA smoke** (manual dispatch or weekly).

## 9. FAA parts (14 CFR) — experimental

Same commands, different authority — the AST is shared. This branch is a
prototype; its shape may change between releases:

```bash
easa-erules fetch far-23
easa-erules extract far-23 "14 CFR 23.2005" --format json
easa-erules query far-23 "stall speed" --json
```

FAA versions are eCFR issue dates, not amendment numbers:

```bash
easa-erules fetch far-23 --version 2026-08-05
```

Cross-references work here too — `refs far-25 "14 CFR 25.1309"` follows `§`
citations found in the text.

**Fidelity.** Tables are flattened to text and images are skipped. Both are
reported in `conversion-report.json` (`table_flattened` warnings, `img` unknown
elements), so check it before trusting anything structural from 14 CFR 25/27/29.

**Scope.** This is a mirror of eCFR regulation text. It carries no Advisory
Circulars, policy or preamble, and it is not a substitute for the applicable
FAA certification basis. Never answer an FAA question with CS material without
saying explicitly that it is comparative.

## 10. Over MCP instead of the shell

```bash
pip install "easa-erules[mcp]"
easa-erules-mcp        # stdio transport
```

Register it in Claude Code:

```bash
claude mcp add easa-erules -- easa-erules-mcp
```

Tools: `list_regulations`, `regulation_info`, `list_cached_versions`,
`list_remote_versions`, `check_regulation_version`, `fetch_regulation`,
`document_outline`, `query_regulation`, `extract_rule`, `get_rule_context`,
`rule_references`, `get_asset`. They return the same envelopes as the CLI,
including `status` and `source`. A typed failure comes back as a payload, not
as a transport error.

For a normal question only two of them are needed: `query_regulation` to find
the designation, then `extract_rule` to get the verbatim text. Pass
`fetch: true` if the publication is not cached yet. Expected call sequence
(checked in Claude Code, headless `claude -p`, against the local fixture
`tests/fixtures/cs-vla-sample.xml` instead of `cs-vla`):

```text
Q: What does CS-VLA say about the factor of safety?
-> query_regulation {"regulation": "cs-vla", "query": "factor of safety"}   status: ok
-> extract_rule     {"regulation": "cs-vla", "rule": "CS-VLA.303"}          status: ok
A: CS-VLA.303: "A factor of safety of 1.5 must be applied to all limit loads
   unless otherwise specified." (+ amendment from the source block)
```

When the publication cannot be fetched, the agent gets `fetch_failed` or
`not_cached` and should say so. The server instructions forbid filling the gap
from memory.
