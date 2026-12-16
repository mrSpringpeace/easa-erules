# easa-erules — User & agent manual

**Version:** 0.3.x
**Audience:** terminal users and LLM agents working with EASA Easy Access Rules (EAR)

This manual is the full reference. For short agent recipes see [`examples/agent-cookbook.md`](../examples/agent-cookbook.md).

---

## 1. What this tool is

`easa-erules` is a **local, deterministic** toolkit for EASA Easy Access Rules XML publications. It:

- fetches a regulation (or a pinned version) from EASA landing pages,
- reads **Flat OPC** / OOXML packages (including official Word **SDT** packaging),
- builds a **canonical Regulation AST**,
- exports **Markdown**, **JSON**, and **HTML**,
- supports **extract**, **FTS5 query**, **cross-reference graph**, and **validation**.

Regulatory text is **never rewritten by an LLM during conversion**. Models should reason on tool output only.

---

## 2. Install

Requires **Python ≥ 3.11**.

```bash
# users (PyPI)
pip install easa-erules

# development (from clone)
uv venv && source .venv/bin/activate
uv pip install -e ".[dev]"
# or: pip install -e ".[dev]"
```

Entry point: `easa-erules`.

Verify:

```bash
easa-erules list
# from a clone with dev extras:
pytest -q
```

Publishing / release process: see [`docs/PUBLISHING.md`](PUBLISHING.md).

---

## 3. Concepts

### 3.1 Pipeline

```text
EASA landing page ──fetch──► cache (XML + meta.yaml + sha256)
                              │
Local XML/DOCX ───────────────┤
                              ▼
                     OpcPackage (Flat OPC / ZIP)
                              ▼
              metadata (erules-export customXml + core props)
                              ▼
                     EasaDocumentParser (topics / SDT / body)
                              ▼
                     Regulation AST ──normalize──►
                              ▼
              Markdown · JSON · HTML · FTS5 · refs · validate
```

### 3.2 Designations

Human-readable rule ids used by `extract` / `refs` / frontmatter:

| Pattern | Example |
|---------|---------|
| Letter-code CS | `CS-VLA.1`, `CS-VLA.303` |
| Numeric CS | `CS-23.2000` |
| AMC (letter) | `AMC VLA 1`, `AMC VLA 21(c)` |
| AMC (numbered) | `AMC1 CS-23.2000`, `AMC2 CS-23.2100` |
| GM | `GM1 CS-23.2010` |
| Sub-paragraph AMC | `AMC VLA 1587(a)(4)`, `AMC CS-22.151(c)(3)` |
| Letter code with dot | `AMC1 CS-LSA.5` (printed "AMC1 LSA.5") |
| AMC to a standard | `AMC1 to ASTM F2245-12d Annex A1.1` |
| Appendix | `Appendix C`, `Appendix I`; CS-VLA appendix paragraphs `A1`, `B11`, `F3` |
| Implementing rules (UAS) | `Article 11`, `UAS.OPEN.010`, `UAS.STS-02.030` |
| AMC/GM to them | `GM1 Article 16(2)(b)(iii)`, `GM1 to AMC1 Article 14(6)`, `Annex A to AMC1 Article 11`, `AMC1 UAS.OPEN.020(1) and (2)` |

Designations keep their printed words (`Article`, not `ARTICLE`); lookups
ignore case and spacing. An AMC or GM that covers several rules keeps the
whole printed list as its designation.

On official EAR packages, **opaque ERulesIds** (e.g. `ERULES-1963177438-8056`) are stored as `erules_id` for uniqueness; designations are derived from export `source-title` and first-line titles.

### 3.3 Cache layout

```text
~/.cache/easa-erules/          # override: EASA_ERULES_CACHE
  <doc-id>/
    source.xml
    meta.yaml
    versions/<slug>/
      source.xml
      meta.yaml
      search.sqlite
      original.zip
```

Migration from 0.2: the shared `<doc-id>/search.sqlite` is no longer used for
versioned catalog sources. The first 0.3 `prepare`/`query` creates schema v2 as
`versions/<slug>/search.sqlite`; schema, parser-version or source-hash mismatch
causes a deterministic rebuild. Ad-hoc local files retain their compatible
per-document cache location.

### 3.4 Built-in catalog

**EASA** — `src/easa_erules/sources/easa.yaml`. Each entry carries `ear_codes`,
its key into EASA's `publication-history.xml`, from which versions, generation
dates and publisher MD5s are read; the **landing page** is the fallback, used
only with a `publication_history_unavailable` warning. Fourteen publications
convert:

`cs-vla`, `cs-lsa`, `cs-22`, `cs-23`, `cs-25`, `cs-27`, `cs-29`, `cs-e`, `cs-etso`, `part-21`, `uas-rules`, `continuing-airworthiness`, `air-ops`, `aircrew`

`cs-etso` converts from Amendment 17 (generated 2026-10-15); earlier amendments
exist as PDF only. Each ETSO is one item designated by its number as printed
(`ETSO-C1e`, `ETSO-2C521`, `ETSO-C44c A1`), each appendix as
`Appendix N to <number>`. Four numbers are printed irregularly in the source and
are kept that way (`ETSO-72c`, `ETSO-C2C512`, `Appendix 2 to ETSO C-199 A1`;
`Appendix1 to` becomes `Appendix 1 to`). Subpart A has no numbered paragraphs,
so there is no `CS-ETSO.1`; the five "FAA Standard associated with …" items
have no designation and are reached through `query`.

One is catalogued but **PDF-only** — EASA publishes no XML export for it, so it
cannot be parsed. It stays in the catalog (`xml_available: false`) so `info`
can say so and commands fail with an explanation rather than a confusing error
from the OOXML reader:

`cs-p`

`tests/test_history.py` checks every entry's format claim against a snapshot of
`publication-history.xml`, so a switch like CS-ETSO's fails a test instead of
going unnoticed.

**FAA (experimental)** — `src/easa_erules/sources/faa.yaml`, served by the
public eCFR API:

`far-21`, `far-23`, `far-25`, `far-27`, `far-43`, `far-91`

EASA is the maintained branch. The FAA branch is a prototype kept because it is
cheap — public-domain text over a structured API — not because this project
aims to become an FAA tool. Treat its output shape as unstable.

FAA versions are eCFR issue dates (`--version 2026-08-05`), not amendment
numbers. With no `--version` the adapter asks eCFR for its latest issue date;
today's date is not a safe default because eCFR lags the calendar.

**FAA accepted standards** — `faa-lsa-standards` (aliases `lsa-standards`,
`mosaic-standards`) in the same file is not regulation text: it is the FAA's
Notification of Availability in the Federal Register of the ASTM standards it
accepts as a means of compliance for light-sport category aircraft (MOSAIC,
14 CFR part 22). Versions are Federal Register document numbers
(`--version 2026-14298`); without `--version` the newest one listed in the
catalog is fetched. It is downloaded through the Federal Register API (the
document's GPO XML) and read only by `standards`; `extract`, `query`,
`convert` and the other commands refuse it with a pointer to `standards`.

`.github/workflows/catalog-health.yml` probes every entry weekly and reports
drift as an artifact without failing the build. For `faa-lsa-standards` it
also searches the Federal Register for a newer FAA consensus-standards notice
the catalog does not list yet, and reports one as drift.

---

## 3.5 Output contract

Every machine-readable output carries the same envelope:

```json
{
  "schema_version": "1.3",
  "status": "ok",
  "source": {
    "regulation_id": "cs-vla",
    "designation": "CS-VLA",
    "issue": "unknown",
    "amendment": "Amendment 1",
    "version_slug": "amendment-1",
    "sha256": "…",
    "retrieved_at": "2026-08-10T09:12:00Z",
    "download_url": "…",
    "landing_page": "…",
    "source_path": "…"
  },
  "warnings": ["issue_not_determined"],
  "…": "command-specific payload"
}
```

### `schema_version`

Versioned independently of the package. Policy:

| Change | Effect |
|--------|--------|
| Breaking change to an existing field | major bump |
| New optional field or new `status` value | minor bump |
| Wording or docs only | no bump |

### `source` and the fail-fast rule

Issue and amendment are never silently `null`. When they cannot be established
the field reads `unknown` **and** a warning is emitted (`issue_not_determined`,
`amendment_not_determined`, `provenance_metadata_missing`). An agent quoting a
requirement must be able to tell "no amendment applies" from "nobody knows".

Provenance comes from the `meta.yaml` written by `fetch`. An ad-hoc local file
has no sidecar, so its integrity is computed from the bytes on disk and its
version fields fall back to whatever the document states.

### `diff`: two sides, two provenance blocks

`diff` reads two versions, so its `source` holds both: `source.from` and
`source.to`, each the usual provenance block. Cite both.

Topics are paired by ERulesId (EASA keeps it across amendments), then by
designation; sections without a designation then by title under the same parent
(`title`), title under the same parent label such as "SUBPART K"
(`title_in_parent`), title alone (`title_anywhere`, when the parent was renamed), the rule
number the title opens with (`title_number`, "21.A.91 …" when the wording of
the title changed) and finally title plus identical text (`title_and_text`).
Every step pairs only keys that are unique on both sides. Nothing is paired by
text similarity: an unpaired topic is `removed` on one side and `added` on the
other. Each listed topic carries `change` (`added`, `removed`, `changed`,
`unchanged`), `match` (which key paired it) and `flags`:

| Flag | Meaning |
|------|---------|
| `text_changed` | The wording changed |
| `stamps_only` | Only provenance lines changed ("[Amdt 23/6]", "ED Decision 2017/013/R") |
| `formatting_changed` | Same words, split or styled differently (paragraph → heading, one paragraph → three) |
| `renamed` | The designation changed (same ERulesId) |
| `title_changed` | The title changed |
| `moved` | The topic sits under another section |
| `occurrences_changed` | A repeated item is printed a different number of times |

Without `--rule` the list carries designations only; `summary` counts every
topic. With `--rule` the topic carries `blocks`: each changed range with the old
(`from`) and new (`to`) blocks, and for replaced wording `words`, the changed
word runs. Text is compared block by block (heading, paragraph, table row,
figure, footnote), whitespace-insensitively; figures compare by image hash.
Footnote markers are compared without their number: they count through the
whole document, so one footnote added early renumbers every later one. The
footnote wording is a block of its own and is compared.
`--limit`/`--offset` page the topic list, or with `--rule` the changed blocks.
When a designation names several topics (Part-21 prints "GM NO 1" under many
rules), `--rule` shows the first, warns `ambiguous_rule` and lists all of them
under `candidates`; ask again with a candidate's `id`.

`error` (exit 1) when both sides are the same publication (identical bytes,
including two slugs of one download), when the source is a file path rather than
a catalog id, or when `--to` is left out and no cached version is marked latest
(every version was fetched with `--version`): the message lists the cached
versions.

### `standards`: what EASA prints about a standard, nothing more

`standards` reports, for each citation of an industry standard (ASTM) in EASA
text, the citing topic, the text as printed (`cited_text`), the standard
number (`standard`, editions and `/M` variants grouped), the `edition` and the
`title`. Edition and title are given only as the EASA text prints them: `null`
when the citation names no edition, and a title only when it fills the rest of
the line or table cell after the citation. Nothing about the content of a
standard is collected. Where EASA names sections of a standard (the AMC tables
of CS-23, "AMC1 to ASTM F2245-12d Sub-chapter …" in CS-LSA), only the standard
and its edition are taken; the full EASA text stays available through
`extract`.

`relation` is `amc_to_standard` for an AMC/GM that EASA designates as AMC *to*
the standard (its `occurrences` is 0 when the body does not cite it again),
otherwise `cited`. Standards are found by pattern (`ASTM F2245-12d`,
`ASTM F44 F3264`, dated `F3061/F3061M-24a`); a citation written another way is
not found, so `no_match` is not evidence that EASA does not cite a standard.

Without `--doc` every EASA publication in the catalog is searched at its
latest cached version. Each group in `results` carries its own `source`;
`searched` lists what was read and `not_searched` what was not (not cached,
PDF only), with the warning `publications_not_searched`. With `--doc` the
result also has the top-level `source`. With `--rule` (needs `--doc`) the
rule, its AMC/GM and related rules are listed under `topics`. `summary` gives
per standard the forms it is cited as, its editions, printed titles and
publications. Citations are stored in the search index of each version, so the
first run over a publication builds it.

**FAA-accepted standards.** `--doc faa-lsa-standards` reads the FAA notice
instead (see 3.4). The result has `categories` (Airplanes, Glider,
Powered-Lift, Gyroplane), each with its `integration_standard` and either
`standards` (each with `designation`, `edition`, `reapproved` — the year in
parentheses, as in `F3331-18 (2023)` — `title`, the 14 CFR `sections` it is
listed against, and `notes`) or, with `--rule "§ 22.110"`, `regulations`: the
section, its caption, its standards and, where the FAA prints no standard, its
`text` ("N/A.", or that no standard has been accepted). `--rule` matches a
section and everything under it (`21.190` finds `§ 21.190(c)` and `(d)`).
`notes` holds the text of every FAA note the result refers to, `all_notes`
every note of the document. **Read the notes**: some add a standard to a
section or take one out for one category. `federal_register` gives the
citation, document number, docket and effective date. Nothing about the
content of any standard is read, and this is not the text of 14 CFR part 22.

**Both sides: `--compare`.** Adds `shared` to any `standards` result: for
every standard in it, where the other authority lists the same standard
number. An EASA result gets the FAA notices (`faa`: designation, edition,
category, 14 CFR sections, the FAA notes); an FAA result gets every cached
EASA publication (`easa`: publication, amendment, topic, designation as
cited). `only_this_side` lists the standards the other side does not list;
`not_searched` what could not be read (an EASA publication not cached, the
FAA notice not fetched). The link is the standard number and nothing more:
`relation` is always `"shared standard"`. It does not make a CS paragraph and
a 14 CFR section equivalent, and the two editions are shown as printed
(`ASTM F2316-12` in CS-LSA, `F2316-12 (2022)` in the FAA notice) without a
claim that they are or are not the same. Nothing is inferred for a standard
found on one side only.

```bash
easa-erules standards --doc cs-lsa --compare                       # CS-LSA's standards, FAA side
easa-erules standards --doc cs-23 --rule "CS 23.2220" --compare
easa-erules standards --doc faa-lsa-standards --rule "§ 22.110" --compare   # and where EASA cites them
```

Set `EASA_ERULES_DISABLE_STANDARDS=1` to remove the command and the MCP tool
`find_standards`.

### `status` and exit codes

| `status` | exit | Meaning |
|----------|------|---------|
| `ok` | 0 | Succeeded, results present |
| `no_match` | 0 | Searched, nothing matched |
| `not_cached` | 3 | Regulation not downloaded — run `fetch` or pass `--fetch` |
| `index_missing` | 4 | Search index damaged — retry with `--rebuild` |
| `fetch_failed` | 5 | Download failed |
| `source_drift` | 6 | Landing page no longer matches the catalog entry |
| `parse_error` | 7 | Source could not be parsed |
| `integrity_error` | 8 | Cached source differs from the recorded SHA-256 |
| `format_unavailable` | 9 | EASA publishes that amendment, but not as XML (e.g. CS-23 Amdt 4, PDF only); the error lists the XML amendments |
| `error` | 1 | Everything else (unknown id, unknown or ambiguous version, bad path); a version error lists the versions that can be pinned |

`no_match` and `not_cached` are deliberately distinct. An agent that reads an
empty result as "this requirement does not exist" is the most common way an
agent pipeline goes quietly wrong.

`format_unavailable` carries `error.alternatives`: what EASA does publish for
that amendment, newest generation per format, each with `version_label`,
`format`, `download_url`, `filename`, `publisher_md5`, `generated_at` and
`convertible: false`. It is a pointer to the official file, nothing more: the
server neither downloads nor reads it. `versions <id> --remote` and
`list_remote_versions` list the same kind of amendment under
`other_format_versions` (with `generations`), apart from `versions`, which
holds only what can be fetched and converted.

---

## 4. CLI reference

| Command | Purpose |
|---------|---------|
| `list` | Built-in regulation catalog |
| `info <id>` | Metadata + cache presence |
| `fetch <id>` | Landing page → download XML → cache + integrity |
| `versions <id>` | List/verify/check/delete exact cached amendments or query remote versions |
| `outline <id\|path> --version SLUG` | Lightweight ordered navigation tree |
| `inspect <id\|path>` | Structure stats, warnings, unknown elements |
| `convert <id\|path> -o DIR` | Markdown / JSON / HTML (`--split`, `--format`) |
| `extract <id\|path> <RULE>` | Single rule (prefer `--format json`) |
| `query <id\|path> "terms"` | Filtered/paginated FTS5 search or filter-only browse |
| `refs <id\|path> <RULE>` | Outgoing / incoming cross-reference graph; with a standard (`"ASTM F2245"`) every topic citing it |
| `diff <id> --from SLUG [--to SLUG]` | Topics added, removed and changed between two cached versions; `--rule` for one topic's text changes |
| `standards [STANDARD] [--doc ID] [--rule RULE] [--compare]` | Where EASA text cites an industry standard (ASTM), with the edition it names; across every cached EASA publication, one publication, or one rule and its AMC/GM. `--doc faa-lsa-standards`: the standards the FAA accepts for light-sport category aircraft, per category and 14 CFR section. `--compare`: the other authority's side of the same standards |
| `validate DIR` | Check a conversion output directory |

MCP server (optional extra): `easa-erules-mcp` exposes the catalog, local and
remote version inventory, version checking, outline, filtered search, rule
context, assets and the legacy operations over stdio. Destructive cache delete
is intentionally not exposed over MCP.

Most commands accept a **registry id/alias** or a **local path**. Use `--fetch` when the id is not cached yet (where supported).

### Examples

```bash
easa-erules list
easa-erules info vla
easa-erules fetch cs-vla
easa-erules versions cs-vla --verify
easa-erules versions cs-vla --remote
easa-erules outline cs-vla --version amendment-1 --json
easa-erules inspect cs-vla
easa-erules convert cs-vla -o ./out --split
easa-erules extract cs-vla CS-VLA.1 --format json
easa-erules query cs-vla "factor of safety" --offset 0 --limit 20 --json
easa-erules query cs-vla "" --material amc --structure appendix --json
easa-erules refs cs-vla CS-VLA.303 --json
easa-erules refs cs-lsa "ASTM F2245" --json      # topics citing any edition
easa-erules standards F2746                       # every cached EASA publication
easa-erules standards --doc cs-23                 # every standard CS-23 cites
easa-erules standards --doc cs-23 --rule "CS 23.2140" --json
easa-erules fetch faa-lsa-standards               # FAA notice, Federal Register
easa-erules standards F2746 --doc faa-lsa-standards
easa-erules standards --doc faa-lsa-standards --rule "§ 22.110"
easa-erules validate ./out
```

### 4.1 Public Python workflow for a UI

The application layer is UI-neutral. A client imports only `easa_erules.api`:

```python
from easa_erules import api

remote = api.list_remote_versions("cs-23")
download = api.fetch_regulation("cs-23", version="Amendment 6")
prepared = api.prepare_regulation("cs-23", "amendment-6")
outline = api.document_outline("cs-23", "amendment-6")
hits = api.query_regulation(
    "cs-23",
    "flight controls",
    version="amendment-6",
    material_categories=["amc", "gm"],
    structure_kinds=["subpart", "chapter"],
    limit=20,
    offset=0,
)
context = api.get_rule_context(
    "cs-23", version="amendment-6", node_id=hits["hits"][0]["id"]
)
```

`query_regulation()` supports `material_categories`, `structure_kinds`,
`within_node_id`, `has_table`, `has_figure`, `fields`, facets and exact totals.
Filters within a group are OR; groups combine with AND. An empty query plus at
least one filter is a deterministic browse operation.

Every parsed read is pinned to `document_id + version_slug`. Parse results use
a thread-safe bounded LRU (three versions by default); `api.clear_memory_cache()`
is the service/testing invalidation hook.

---

## 5. Metadata sources (real EAR packages)

Official packages expose metadata beyond body text:

1. **`customXml` erules-export document** (`http://www.easa.europa.eu/erules-export`)
   - Document: `source-title`, `guid`, `pub-time`, domain, etc.
   - Per topic: `sdt-id`, `ERulesId`, `source-title`, `TypeOfContent`, `RegulatorySource`, `AmendedBy`, `ParentIR`, dates, …
2. **Word SDT** `w:sdtPr/w:id` linked to export `sdt-id`
3. **`docProps/core.xml`** / **app.xml** — Dublin Core title, created/modified, company

Fixture documents use inline `erules:metadata` elements instead; both paths populate `document.easa_metadata` and per-node `metadata.easa`.

---

## 6. Validation & conversion report

After `convert`, `conversion-report.json` and `easa-erules validate` report:

- topic counts vs source SDT/topic elements,
- **conflicting** `erules_id` values — the same id on items with a different
  designation, title or body, which means the id no longer identifies one item
  (an error),
- **repeated** `erules_id` values — the same item printed more than once with
  identical content. An AMC or GM covering several rules appears under each of
  them; Part-21 has 25 such items across 67 occurrences. This is how EASA
  publishes them, so it is recorded as a warning, not a failure,
- missing assets, unresolved internal refs,
- empty text nodes and other structure issues.

Philosophy: **no silent content loss** — unknown structures become warnings/errors.

---

## 7. Agent rules of engagement

1. Prefer `query` / `extract` / `refs` with JSON over dumping full regulations into the model context.
   About an industry standard, state only what `standards` returns (designation, edition, printed title, citing topic); never its content.
2. Never hand-write or “fix” regulatory text from model memory.
3. After bulk `convert`, run `validate`.
4. Ground answers only on tool output; cite designation + source title when answering.
5. If `extract` misses, try `query` then extract the hit’s designation.

Thin skills live under `skills/{generic,codex,claude-code,opencode}/`.

---

## 8. Development & testing

```bash
pytest                                  # offline; real-sample tests skip
python tests/real_samples/fetch_samples.py   # pull the pinned publications
pytest -m real_sample -v
EASA_ERULES_LIVE=1 pytest -k live -v    # network smokes (EASA + eCFR)
ruff check src tests scripts
```

Real EASA publications are **not** stored in this repository — only their pins.
See [`LEGAL-REVIEW.md`](LEGAL-REVIEW.md) and `tests/real_samples/README.md`.

| Suite | Role |
|-------|------|
| `tests/fixtures/` | Synthetic Flat OPC units |
| `tests/golden/` | Frozen MD/JSON/report regressions |
| `tests/real_samples/` | Pinned CS-VLA + CS-23 (fetched, not committed) |
| `tests/test_contract.py` | schema_version, provenance, status/exit codes |
| `tests/test_refdetect.py` | Cross-references detected in plain text |
| `tests/test_faa_adapter.py` | eCFR → shared AST |
| `tests/test_standards.py` | Standards cited in EASA text: collection, index, query |
| `tests/test_noa.py` | FAA notice of accepted standards: tables, notes, download |
| `tests/test_mcp_server.py` | MCP tools match the library results |
| `tests/test_designation.py` | Designation extractor |
| `tests/test_export_metadata.py` | Export customXml + real designations |

### CI

- **CI** (`ci.yml`) — install, ruff, pytest on push/PR, plus a pinned real-sample smoke.
- **Catalog health** (`catalog-health.yml`) — weekly reachability probe of every
  catalog entry; reports drift as an artifact and never fails the build.
- **Live EASA smoke** (`live-smoke.yml`) — manual / weekly fetch of `cs-vla` and `cs-25`.

---

## 9. Multi-authority adapters

```python
from easa_erules.adapters import get_adapter

get_adapter("easa").capabilities()  # production   — EAR XML / Flat OPC
get_adapter("faa").capabilities()   # experimental — 14 CFR via the eCFR API
```

Both land in the same Regulation AST, so `extract`, `query` and `refs` work
against either authority unchanged:

```bash
easa-erules fetch far-23
easa-erules extract far-23 "14 CFR 23.2005"
easa-erules query far-23 "stall speed" --json
```

The eCFR mapping is literal: `DIV5` part → document, `DIV6`/`DIV7` subpart →
section, `DIV8` → requirement with a `14 CFR 23.2000` designation. FAR
citations (`§ 25.1309`, `§§ 25.1309, 25.1322 and 25.1353`, `14 CFR 23.2005(a)`)
are detected in running text and resolved like EASA designations.

**Known limitations, and how you find out about them.** Tables are rendered as
running text and images are not extracted — but neither is dropped in silence.
Each flattened table produces a `table_flattened` warning naming the section,
row and cell count, and each image is recorded as an unknown element. On
14 CFR 25 that is 32 tables and 88 images, all visible in
`conversion-report.json`. Do not rely on the FAA branch for anything that
depends on table structure.

There is **no ASTM adapter**. Those standards are paywalled and cannot be
redistributed, so there is nothing an adapter could fetch.

> **Scope warning.** This tool is not a source for the FAA certification basis
> in the sense that matters for certification: the FAA branch mirrors eCFR text
> only, with no Advisory Circulars, no policy, no preamble. Never let CS
> material stand in for an applicable FAA rule — see the `Scope and
> applicability` section in `skills/generic/SKILL.md`.

---

## 10. Design principles

- **Deterministic conversion** — same source + parser version → same AST / ids / exports  
- **No silent content loss** — unknown elements and failed structures are reported  
- **AST in the middle** — no direct XML → Markdown hacks  
- **Agent-first CLI** — stable JSON shapes for extract / query / refs  
- **EASA first** — multi-authority adapters only after EASA designation quality is solid  

---

## 11. Troubleshooting

| Symptom | What to try |
|---------|-------------|
| "published by EASA as PDF only" | `cs-p` has no XML export; use the PDF from the landing page. `cs-etso` has XML from Amendment 17 on |
| `extract` warns `repeated_in_source` | The item is printed under several rules; `occurrences` says how many. The bodies are identical |
| `extract` finds nothing | `query` for keywords; check designation form (`CS-VLA.1` vs `CS-VLA 1`) |
| Stale search hits | `query … --rebuild` |
| Fetch fails | Check network; run `python scripts/catalog_health.py` to see whether the landing page drifted |
| `no_match` on a rule you expect | Confirm the regulation **and amendment** — `no_match` is not proof of absence |
| `not_cached` (exit 3) | `easa-erules fetch <id>`, or pass `--fetch` |
| Topic count mismatch | Re-fetch; inspect warnings; confirm package is full EAR XML export |
| Large package slow | Use `query`/`extract` instead of full convert; CS-25+ is heavy |

---

## 12. License and attribution

MIT for the software — see root `LICENSE`.

The MIT grant covers this software only. Regulatory text retrieved through the
tool is not re-licensed: EASA Easy Access Rules are reproduced with
acknowledgement per [EASA's copyright policy](https://www.easa.europa.eu/copyright-disclaimer),
and 14 CFR is US Government work in the public domain. The full statement is in
the root [`NOTICE`](../NOTICE); the reasoning behind it is in
[`LEGAL-REVIEW.md`](LEGAL-REVIEW.md).
