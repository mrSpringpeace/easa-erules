# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

## [0.10.1] - 2026-12-16

### Fixed
- **An unknown or ambiguous version reported as `source_drift`.** Pinning a
  version EASA does not have (`amendment-99`), or one that matches several
  (`Amendment 6` for CS-23 Amendment 6 / Issue 4 and / Issue 5), failed with
  `source_drift` and the hint that the catalog needs updating. It is the
  caller's input, so it is now `error` (exit 1), like an unknown document id;
  the message still lists the versions that can be pinned. `source_drift`
  stays for what EASA really changed.

## [0.10.0] - 2026-12-16

### Added
- **Link to the EASA PDF for an amendment published without XML.**
  `format_unavailable` now carries `error.alternatives`: what EASA publishes
  for that amendment (CS-23 Amendment 4: the PDF), with download URL, file
  name, the publisher's MD5 and generation date, and `convertible: false`.
  `versions --remote` / `list_remote_versions` list such amendments under the
  new `other_format_versions`, apart from `versions`; they were hidden before.
  The CLI prints the link. The server does not download or read the file.

### Changed
- Contract schema 1.3: `error.alternatives` and `other_format_versions`.

## [0.9.0] - 2026-12-16

### Fixed
- **An amendment published only as PDF reported as `source_drift`.** EASA's
  publication history lists CS-23 Amendment 4 (and Initial issue to
  Amendment 5 / Issue 2) as PDF only. Pinning one of them failed with
  `source_drift` and the hint that the catalog needs updating, and the error
  listed the PDF amendments as "Available". The catalog was right; the
  amendment just has no XML. It now fails with the new status
  `format_unavailable` (exit 9), names the format EASA does publish, and lists
  only the XML amendments. A version that does not exist at all lists only
  XML amendments too.

### Changed
- Contract schema 1.2: new status `format_unavailable`.

## [0.8.1] - 2026-12-15

### Fixed
- **Repeated AMC/GM reported as conflicting ERulesIds.** Footnote markers
  (`[^n]`, added in 0.6.0) count through the whole document, so each printing
  of a repeated item cites its footnote under another number, and validation
  took that for differing content. Part-21 showed 4 conflicts, Air-Ops 1, and
  the weekly catalog health went red (2026-12-14). Validation now compares
  text without footnote numbers, as `diff` already did; Part-21 is back to
  0 conflicts and 25 repeated items, Air-Ops to 0 and 16.

## [0.8.0] - 2026-12-09

### Added
- `standards`: where EASA text cites an industry standard (ASTM), with the
  edition it names (CLI `easa-erules standards`, `api.find_standards`, MCP
  `find_standards`). Searches every cached EASA publication, one publication
  (listing every standard it cites) or one rule with its AMC/GM. Reports the
  citing topic, the text as printed, the standard number, the edition, and the
  title only where EASA prints it after the citation. Nothing about the content
  or sections of a standard. AMC that EASA designates "AMC1 to ASTM …" are
  marked `amc_to_standard`. `EASA_ERULES_DISABLE_STANDARDS=1` removes the
  command and the tool. The search index stores the citations (schema 3, so
  indexes are rebuilt once).
- `faa-lsa-standards` (FAA catalog): the FAA's Notification of Availability in
  the Federal Register (2026-14298, 91 FR 43524) of the ASTM standards it
  accepts for light-sport category aircraft (MOSAIC, 14 CFR part 22).
  `fetch` downloads it through the Federal Register API; `standards --doc
  faa-lsa-standards` lists per aircraft category the integration standard,
  each accepted standard with edition, reapproval year, title, the 14 CFR
  sections it is listed against and the FAA's notes, or with `--rule
  "§ 22.110"` one section. Other commands refuse it. Catalog health checks
  it and reports a newer FAA notice the catalog does not list.
- `standards --compare` (MCP `compare`): the EASA and FAA sides of the same
  standards, joined by standard number. An EASA result gets where the FAA
  notices list each standard (edition, category, 14 CFR sections, notes); an
  FAA result gets where cached EASA publications cite it. Labelled "shared
  standard", never an equivalence; both editions as printed; standards on
  one side only are listed as such.
- Reference detection: "ASTM F44 F3264" (committee, then the standard, as the
  CS-23 AMC tables print it) is a citation of F3264.

### Fixed
- `info` failed for every FAA entry (no landing page); it now shows the eCFR
  part or the Federal Register documents.
- Commands reading the cache created an HTTPS client each time, which loads
  the certificate store (about 0.3 s); it is now created only for downloads.

## [0.7.0] - 2026-12-09

### Added
- `diff`: what changed between two cached versions of a publication
  (CLI `easa-erules diff <id> --from <slug> --to <slug>`, `api.diff_regulation`,
  MCP `diff_regulation`). Lists topics added, removed and changed with flags
  (`text_changed`, `stamps_only`, `formatting_changed`, `renamed`,
  `title_changed`, `moved`); `--rule` gives one topic's changed blocks with the
  old and new text. Topics pair by ERulesId, then designation, never by text
  similarity. `source` carries `from` and `to` provenance.

### Fixed
- `fetch <id>` without `--version`, when the latest version was already in the
  cache from a pinned fetch (`--version`), reported success but left no
  "latest" copy, so every read without `--version` returned `not_cached`.
  It now makes that version the default, as a fresh download does.
- FAA: fetching an older eCFR date (`fetch far-23 --version 2024-01-02`) moved
  the cache's "latest" copy back to that date. Like the EASA branch, only an
  unpinned fetch updates it now.
- Part 21: most topics had no designation, so `extract part-21 21.A.91`
  returned `no_match` (0.6.0 covered every other publication, not Part 21).
  Designations keep the printed form: `21.A.91`, `21L.A.1`, `21.1`,
  `GM1 21L.A.63`, `GM 21.2`, `AMC No 1 to 21.A.3A(a)`,
  `GM No. 2 to 21.A.239(a)`, `AMC-ELA No 1 to 21.A.165(a);(b)`,
  `AMC No 1 to 21.A.263(c)(5), (8) and (9)`, `AMC1 21.A.5 (d) & (e)`,
  `Appendix A to AMC 21.A.15(b)`, `Appendix B to point 21L.A.103`,
  `AMC No 1 to Appendix XII`. Topics without one fall from 1092 to 14
  (November 2025), 1086 to 12 (July 2024) and 541 to 10 (October 2022);
  those left are headings such as "EASA FORMS" and "GM1 Annex I Definitions",
  printed the same way in Air Ops. The rules themselves are now
  implementing-rule topics rather than undesignated sections.
- Part 21: "AMC No 1 to …" became `AMC NO 1` (dozens of times) and
  "GM 21.2" became `GM CS-21.2`; a Part 21 point is no CS paragraph.
- Part 21, revision from October 2022: the whole regulation hung under the
  front-matter section "Incorporated amendments". That revision prints a
  bare "Annex I" heading but no "PART 21" heading, which is what closed the
  front matter in later revisions. A bare "Annex I" (title case) now opens a
  part; in July 2024 Part 21 Light moves from "Appendices" to "Annex Ib".
- Designations of every other cached publication (CS-VLA, CS-LSA, CS-22,
  CS-23, CS-27, CS-29, UAS, Continuing Airworthiness, Air Ops, Aircrew,
  FAR 23) are unchanged, compared topic by topic.

## [0.6.1] - 2026-12-08

### Fixed
- UAS: the parts of the Annex to Regulation (EU) 2019/945 (class C0–C6
  requirements, conformity assessment modules, noise), the attachments and
  the recitals were outline headings only, so search, context and extract
  could not reach them. A section that holds its wording directly (no rules
  or subsections inside) is now a topic of its own; the UAS index grows from
  277 to 301 topics. Other publications are unchanged.
- `extract_rule` over MCP: a long AMC (about 60 000 characters, e.g.
  AMC1 UAS.OPEN.020(4)(b)) exceeded what agent hosts accept as one tool
  result. Content now comes in pages of whole blocks (`max_chars`,
  `content_offset`, `content_page`, warning `content_truncated`).
- `material_categories` accepts any case ("AMC" as well as "amc").

### Added
- `extract` finds a topic by the `id` of a search hit, for topics without a
  designation.

## [0.6.0] - 2026-12-08

### Fixed

- 143 topics had no designation, so a search hit could not be passed to
  `extract`: 115 in the UAS rules, 15 in CS-VLA, 9 in CS-22, 4 in CS-LSA.
  Designations now cover:
  - sub-paragraphs of any depth: `AMC VLA 1587(a)(4)`, `AMC CS-22.151(c)(3)`
    (only one level was recognised);
  - UAS: `Article 11`, `UAS.OPEN.010`, `GM1 Article 16(2)(b)(iii)`,
    `GM1 AMC1 Article 11`, `GM1 to AMC1 Article 14(6)`, `AMC1bis Article 11`,
    `Annex A to AMC1 Article 11`, and an AMC/GM covering several rules keeps
    the printed list: `AMC1 UAS.OPEN.020(1) and (2)`,
    `AMC1 UAS.STS-01.030(1)&(3) and UAS.STS-02.030(1)&(3)`;
  - CS-LSA: `AMC1 CS-LSA.5` (printed "AMC1 LSA.5"),
    `AMC1 to ASTM F2245-12d Annex A1.1`;
  - appendices: `Appendix C`, `Appendix I`, and the CS-VLA appendix
    paragraphs `A1` … `F5` (only directly after their own appendix).
- The articles and rules of the UAS regulations themselves (108 topics:
  `Article 1` …, `UAS.OPEN.010` …) were missing from the search index
  because they had no designation; `query uas-rules` found only AMC and GM.
- UAS designations keep their printed words: `GM1 Article 1`, not
  `GM1 ARTICLE 1`. The old form still finds the same topic.
- CS-22 "AMC 22 - Appendix K paragraph 1.1" was designated `AMC CS-22.21`,
  taken from a sentence in its body.
- A table of contents no longer counts as citing every rule it lists
  (UAS: 15 false `referenced_by` entries for UAS.OPEN.020 alone).
- `--json` output piped on Windows crashed with `UnicodeEncodeError`
  (cp1250 cannot encode "ρ" or "≤"); it is now always UTF-8.

### Added

- ASTM citations in the text ("ASTM F2245-12d", "ASTM F3264",
  "F3061/F3061M-20" in CS-23 tables) are references of type `standard`.
  `refs cs-lsa "ASTM F2245"` lists every topic citing any edition. A
  standard is outside the document, so it is never `resolved` and is not
  reported as a broken link. Only the citation is recorded, no ASTM text.
- `extract` references and `refs` edges carry `reference_type`
  (`internal` or `standard`).
- UAS rules cited in running text (`UAS.OPEN.020(1)`, `AMC1 UAS.STS-01.030`)
  are detected as cross-references (UAS: 2 references before, 135 now, 132
  resolved). A citation such as "AMC1 UAS.OPEN.020(5)(c)" resolves to the
  AMC designated by the whole list ("AMC1 UAS.OPEN.020(5)(c) and (d), …").
- Search covers footnote text: a word that appears only in a footnote
  finds the topic citing it (37 UAS topics have such footnotes).

### Removed

- `uv.lock`: last regenerated for 0.2.1, and neither pip nor `uv pip`
  reads it.

## [0.5.3] - 2026-12-08

### Fixed

- `extract` returned a CS rule with its text under `content` but an AMC or GM
  under `children` (with different keys), so a consumer reading `content` got
  nothing for AMC/GM. Every topic now has the same shape: `type`, `id`,
  `erules_id`, `rule`, `designation`, `title`, `metadata`, `content`,
  `references`. Seen in a Claude Code test on CS-VLA ground loads.
- `extract`'s `references` was always an empty list. It now lists the
  cross-references written in the topic's own text, which an agent could
  otherwise read as "this rule references nothing". A heading that repeats
  the topic's own designation is not listed.
- Text the paragraph parser dropped, found by comparing every paragraph of the
  cached publications with the raw XML:
  - Word equations (`m:oMath`, `m:oMathPara`; 176 paragraphs in CS-22, CS-VLA,
    CS-23 and UAS) were left out, some paragraphs ending up empty. They are now
    written as one line, e.g. `n=1+(ρ_0Va)/(Mg/S)`, `VS √(n)`, `10^(-5)`
    (new `parser/omml.py`).
  - Non-breaking hyphens (`w:noBreakHyphen`; 83 UAS paragraphs) vanished, so
    "UAS.STS-02.030" read "UAS.STS02.030". They are now a plain hyphen.
  - Symbol-font characters (`w:sym`; UAS "ARC-d → ARC-c", "Yes ☐ No ☐") are
    mapped to Unicode; an unknown one becomes U+FFFD instead of nothing.
  - Content inside inline content controls (`w:sdt`; 121 UAS checkboxes lost
    their ☒/☐), smart tags, custom XML, simple fields and tracked insertions.
    Tracked deletions stay out.
- `extract` and `refs` accept a designation as the text prints it:
  "CS-VLA 725" finds CS-VLA.725 instead of returning `no_match`.
- Footnotes were skipped: the reference in the text vanished and
  `footnotes.xml` was never read, so 194 footnotes (188 in the UAS rules,
  e.g. Official Journal references) were nowhere in the output. The text now
  keeps a marker `[^n]` (n counts footnotes in document order; the PDF may
  restart numbering on each page), `extract` lists each rule's footnotes
  under `footnotes`, and Markdown export writes `[^n]: …` definitions. A
  footnote with its own printed mark ("*") keeps that mark.
- The reference detector merged footnote markers and equations into the
  surrounding text and lost what they were; text with metadata now stays
  separate.
- `extract` `references` and `footnotes` now include those in table cells.
- eCFR appendices (`DIV9`, e.g. "Appendix A to Part 23—Instructions for
  Continued Airworthiness") lost their heading; they are now titled sections
  that `extract` finds by "Appendix A to Part 23".
- `versions` on a document with nothing downloaded returned `ok` with an
  empty list; it now returns `not_cached` (exit 3) with the fetch hint.
- Error results now carry `warnings` (empty) like every other result.

### Changed

- MCP server instructions: when nothing relevant is found, say what was
  searched and that it does not prove absence, instead of answering "no"; do
  not try or cite paragraph numbers known from another code. Seen in a
  Claude Code test that answered "CS-VLA has no pressurized-cabin
  requirements" and cited CS-23 paragraphs no tool returned. The envelope
  description now matches the results: failures carry `error` and
  `warnings`, not `source`.

- `publish.yml` lists each release in the MCP Registry after the PyPI upload
  (job `mcp-registry`: GitHub OIDC login, `mcp-publisher` v1.8.23 pinned and
  verified with cosign). It stops if `server.json` does not match the release
  tag and waits for the version to appear on PyPI first.

## [0.5.2] - 2026-12-08

### Added

- `server.json` for the MCP Registry (`io.github.mrSpringpeace/easa-erules`,
  PyPI package, stdio) and the ownership marker in the README. Registry
  clients run the package's own command, so the server is also reachable as
  `easa-erules mcp` (`uvx --from "easa-erules[mcp]" easa-erules mcp`).
  `tests/test_server_json.py` keeps the pinned versions equal to the package
  version, so a release has to bump `server.json` too.

## [0.5.1] - 2026-12-08

### Changed

- MCP server instructions: find a designation with `query_regulation` instead
  of guessing it, and when the text cannot be obtained, report the status and
  do not fill in requirements from memory. Seen in a Claude Code test where
  the fetch was blocked and the agent answered from recall.
- CI installs the `[mcp]` extra, so `tests/test_mcp_server.py` runs instead of
  being skipped.
- Agent cookbook: full MCP tool list, `claude mcp add` registration and the
  two-tool path (`query_regulation` → `extract_rule`).

### Fixed

- Cross-references written as bookmark hyperlinks (`<w:hyperlink w:anchor=…>`,
  no URL) were dropped together with their text, so quoted rules had holes:
  CS-VLA 726(a) read "requirements of  to  is shown … meets  except". The
  link text now stays in the paragraph and is detected as a reference, also
  when Word splits it across runs. Affects every EAR publication (CS-VLA 369
  such links, CS-22 599, CS-23 313, UAS 942). A hyperlink whose relationship
  does not resolve keeps its text as well. Search indexes built by an earlier
  version are rebuilt automatically on first use after upgrading.

## [0.5.0] - 2026-11-30

### Added

- Catalog: `continuing-airworthiness` (Reg. 1321/2014, Part-M/145/66/CAMO,
  code `95CADA`), `air-ops` (Reg. 965/2012, `4E4220`) and `aircrew`
  (Reg. 1178/2011, `CEB6F1`; the October 2026 revision EASA published on
  2026-11-19).
- `scripts/make_history_fixture.py` rebuilds the committed subset of
  `publication-history.xml` from a downloaded copy.

### Fixed

- `publication-history.xml` failed to parse from late November 2026: EASA
  back-filled an Occurrence Reporting generation whose code is lower case
  (`03c2c2_2023-09-27_…`). The resolver fell back to the landing page for
  every document, losing the version list and the MD5 check. EAR codes are
  now matched case-insensitively and stored upper-case.

### Changed

- Test fixture refreshed from the 2026-11-30 copy (302 entries; 170 kept).
- GitHub Actions moved to their Node.js 24 majors: `actions/checkout@v7`,
  `actions/setup-python@v7`, `actions/upload-artifact@v7`,
  `actions/download-artifact@v8` (Node.js 20 is deprecated on the runners).

## [0.4.0] - 2026-11-06

### Added

- `sources/history.py`: parser and cache for EASA's
  `publication-history.xml` (announced 2026-11-05), which lists every EAR
  generation with its download link and MD5. Structural surprises raise
  `PublicationHistoryFormatError`; a malformed download never replaces the
  cached copy. Not yet used by the resolver or downloader.
- Catalog: `ear_codes` on every EASA entry, the stable key into that file
  (Part-21 has two). `tests/test_history.py` checks each code against a
  committed subset of the 2026-11-06 file.
- `fetch` checks every download against the MD5 that EASA publishes before it
  writes anything. On a mismatch it raises `PublisherChecksumError` and
  returns `integrity_error`. `meta.yaml` now records `inventory`,
  `publisher_md5`, `publisher_md5_verified`, `generated_at`,
  `history_file_name`, `notes` and `resolver_warnings`.
- `versions --remote` rows gain `inventory`, `publisher_md5`, `generated_at`,
  `history_file_name`, `notes` and `generations` (how many times EASA
  generated that version). The envelope carries the resolver's warnings.
- `versions --check` freshness gains `matched_by` (`version_slug`,
  `publisher_md5` or `version_slug_prefix`) and `remote_version_slug`.
- `scripts/catalog_health.py` (weekly CI job) reads the history once. It
  reports drift when an entry fell back to the landing page, when
  `catalog_format_problem()` disagrees with the live history, or when the
  landing page's latest XML names another version than the history
  (`landing_page_agrees()`). On 2026-11-06 it reported 18/18 ok and all 11
  landing-page comparisons agreed.
- `tests/test_history.py` ties every catalog entry's `xml_available` and
  `preferred_format` to the committed history snapshot.

- `scripts/drift_issue.py` and two steps in the weekly catalog-health
  workflow. When it finds drift (or no report, or an unreadable
  publication-history.xml), the workflow opens one issue labelled
  `catalog-drift`, or comments on the open one. When the report is clean
  again, the workflow closes that issue. Before this, drift showed up only
  in an artifact.
- The catalog-health workflow re-enables itself and `live-smoke.yml` every
  run. GitHub disables scheduled workflows after 60 days without repository
  activity. Live smoke was found `disabled_inactivity` on 2026-11-06.

### Changed

- **`cs-etso` converts.** EASA publishes it as XML from Amendment 17
  (generated 2026-10-15). It was fetched and parsed on 2026-11-06: 294/294
  topics, 0 conflicting ERulesIds, publisher MD5 verified. Earlier amendments
  remain PDF only.
- ETSO numbers are designations: `ETSO-C1e`, `ETSO-2C521`, `ETSO-C44c A1`,
  `Appendix 1 to ETSO-C6e`. 277 of the 284 CS-ETSO Amdt 17 topics carry one;
  the rest are the two Subpart headings and five "FAA Standard associated
  with …" texts. Irregular numbers in the source (`ETSO-72c`, `ETSO-C2C512`,
  `ETSO C-199 A1`) are kept as printed. Designations in cs-vla, cs-22,
  cs-23 (Amdt 5 and 6), cs-lsa and uas-rules did not change (diffed
  node by node).
- ETSO citations in running text ("ETSO-C6e", "ETSO-2C521", "ETSO-C44c A1")
  are references. On CS-ETSO Amdt 17 there are 324 of them and 263 resolve.
  A citation of an unamended number resolves to the amended item when it is
  the only one ("ETSO-C146e" -> "ETSO-C146e A1"). A different revision
  letter is never matched ("ETSO-C113" is not "ETSO-C113b"). References in
  the other cached publications are unchanged (diffed node by node).
- `extract` and `rule_context` no longer warn `repeated_in_source` because
  an item's own heading repeats its designation. The old lookup counted that
  heading as a second occurrence: 269 CS-23, 327 CS-22, 10 CS-LSA and 54 UAS
  items were affected. Every dropped match was checked to be a heading inside
  the kept item. The real repeats (CS-22: 1, UAS: 6) are still reported.
- The resolver takes versions from `publication-history.xml` for every
  catalog entry with `ear_codes`, and lists all past XML generations instead
  of only the current one. It falls back to the landing page only with a
  `publication_history_unavailable` / `_has_no_entries` warning.
- "Latest" now means the newest generation date, not the highest amendment
  number. They differ for CS-29: Amendment 10 XML (2022-12-19) predates 11.
- **Slug change:** "CS Amendment N, AMC/GM Issue M" becomes
  `amendment-N-issue-M`. CS-23 has two generations of Amendment 6, with
  AMC/GM Issue 4 and Issue 5, which used to share the slug `amendment-6`. A
  pin of "Amendment 6" is now rejected as ambiguous and the error lists both
  slugs. Copies cached under the old slug still work offline, and
  `versions --check` finds them by the MD5 of `original.zip`, or by a
  one-to-one slug prefix.
- Version pins match whole tokens only, so "Amendment 1" no longer matches
  "Amendment 10".
- A shallow `versions --check` on a copy fetched from the landing page, when
  the remote listing comes from the history, reports `unknown` with
  `shallow_check_not_comparable` instead of comparing URLs. The reason: the
  CS-23 Amdt 5 landing-page ZIP and the history ZIP differ in MD5, but the
  XML inside is byte-identical (checked 2026-11-06). `--deep` decides.

- `tests/test_golden.py` compares split-file names with `/` on every OS, so
  the golden test also passes on Windows.

## [0.3.0] - 2026-08-11

UI-enabling release. The core remains presentation-neutral; a separate UI can
complete catalog → versions → fetch → prepare → outline → filtered search →
rule context → asset using only public operations.

### Added

- Contract schema 1.1 and `integrity_error` (exit 8).
- Local/remote version inventories, exact version resolution, shallow/deep
  freshness checks and safe amendment deletion with latest-pointer repair.
- `prepare_regulation`, deterministic outline/breadcrumb navigation, previous
  and next topics, Requirement ↔ AMC/GM relationships and uniform rule context.
- Safe embeddable HTML fragments and parser-owned base64 asset retrieval.
- Thread-safe bounded parse LRU with explicit invalidation hook.
- Search schema v2 with per-amendment databases, exact totals, offset/limit,
  material and structure filters, subtree scope, table/figure flags, field
  restriction, facets and filter-only browse.
- CLI `versions` and `outline`; filtered query options; corresponding read-only
  MCP operations (destructive deletion remains CLI/library only).

### Changed

- Every ordinary cached read verifies a present sidecar SHA-256.
- Search indexes now live beside each version's source rather than being shared
  by all amendments. Old indexes are rebuilt automatically.
- Table cells, nested tables, captions and figure descriptions participate in
  deterministic plain-text search.
- Package version is 0.3.0; existing extract/query/refs, CLI and MCP inputs stay
  backward compatible.

## [0.2.1] - 2026-08-10

Follow-up to 0.2.0, working through the four escalated decisions. The catalog
was verified end to end for the first time, which surfaced two more defects.

### Fixed

- **The resolver silently substituted the wrong format.** When a landing page
  offered no XML, `select_publication` fell back to any publication and handed
  back a PDF labelled as the XML export. `cs-p` and `cs-etso` failed several
  layers down with "Downloaded content is not XML or ZIP". Now it raises with
  the formats that are actually available, and both entries are marked
  `xml_available: false` so commands explain themselves instead.
- **`catalog_health.py` reported those entries as green** because it only
  checked that *a* publication was selected. It now verifies the format and,
  with `--deep`, downloads and parses every entry.
- **The catalog's `preferred_format` never took effect** — a hardcoded `"xml"`
  default in `resolve()` always won over the YAML value.
- **Repeated ERulesIds were treated as corruption.** An AMC or GM covering
  several rules is printed once under each of them with the same id; Part-21
  has 25 such items across 67 occurrences. Validation now separates
  `repeated_erules_ids` (identical designation, title and body — a warning)
  from `duplicate_erules_ids` (differing content — an error). Part-21 and
  `uas-rules` validate cleanly.
- **The FAA adapter never resolved references.** Reference resolution moved to
  a shared `resolve_document_references`, used by both authorities. It also
  counted subpart containers as AST topics but not as source topics, producing
  a false `topic_count_mismatch` on every part.

### Added

- **`NOTICE`** bounding the MIT grant: it covers the software only, not
  regulatory text. Records EASA's attribution requirement and 14 CFR's public
  domain status.
- **FAR citation detection** — `§ 25.1309`, `§§ 25.1309, 25.1322 and 25.1353`,
  `14 CFR 23.2005(a)`, including the tail of a citation list. 14 CFR 25 goes
  from 0 to 695 detected references, 660 of them resolved.
- **The FAA adapter now reports what it cannot model.** Each flattened table
  produces a `table_flattened` warning with section, row and cell counts; each
  image is recorded as an unknown element. On 14 CFR 25 that is 32 tables and
  88 images, all visible in `conversion-report.json`. The "no silent content
  loss" rule now holds on the experimental branch too.
- **`extract` reports `occurrences`** and warns `repeated_in_source` when the
  publisher prints an item more than once, instead of silently returning the
  first of seven.
- `catalog_health.py --deep` and `--only`; the weekly workflow runs deep.

### Changed

- **The FAA branch is labelled experimental** throughout. EASA remains the
  maintained branch, and the package keeps the name `easa-erules` — see
  `docs/STATUS.md` for the reasoning.
- **Git history is not being rewritten.** EASA's copyright policy authorises
  reproduction with acknowledgement, and the "Official Publication" clause that
  prompted the concern is a disclaimer, not a copyright carve-out. Publications
  stay out of the repository on engineering grounds. See `docs/LEGAL-REVIEW.md`.
- Validation reports carry `repeated_erules_ids`; the duplicate error type is
  now `conflicting_erules_id`.

## [0.2.0] - 2026-08-10

Agent-facing release. The JSON shape changed — see **Breaking** below.

### Fixed

- **`query` crashed on CS-VLA.** Sections sharing a title (CS-VLA has five
  `GENERAL` sections) were assigned the same node id, which violated the unique
  constraint on the FTS index. Deterministic ids are now deduplicated within a
  document.
- **Broken image and rule links for parenthesised designations.** `AMC VLA
  613(c)` produced `![](assets/amc-vla-613(c).png)`, which truncates at the
  first `(`. Markdown link destinations are percent-encoded; the validator
  decodes before checking the path.
- **`--json` output was not always parseable.** `rich` soft-wrapped long values,
  so piping into `jq` could fail. Machine-readable output now goes to stdout as
  plain JSON.

### Breaking

- Every machine-readable output is wrapped in a versioned envelope:
  `schema_version`, `status`, `source`, `warnings`, then the command payload.
  `extract` results moved under `rule`, `refs` under `refs`, `fetch` under
  `fetch`. `schema_version` is `1.0` and is versioned independently of the
  package.
- Commands exit with a status-specific code: `ok`/`no_match` 0, `not_cached` 3,
  `index_missing` 4, `fetch_failed` 5, `source_drift` 6, `parse_error` 7,
  `error` 1.
- Real EASA publications are no longer committed to the repository. Fetch them
  with `python tests/real_samples/fetch_samples.py`; tests marked `real_sample`
  skip when they are absent. See `docs/LEGAL-REVIEW.md`.
- The ASTM adapter stub was removed. Those standards are paywalled and cannot be
  redistributed, so the extension point promised something that was never coming.

### Added

- **Provenance in every output.** A `source` block naming the regulation, issue,
  amendment, sha256, retrieval time and download URL. Issue and amendment fail
  fast to `unknown` with a warning rather than a silent `null`. The same block
  appears in Markdown frontmatter, `metadata.yaml` and `conversion-report.json`.
- **Cross-references detected in running text.** Official EAR packages rarely
  mark citations up as elements, so the reference graph was near-empty on real
  documents. A normalization pass now finds designations in text — including
  ones Word split across runs — and sub-paragraph citations resolve to their
  parent rule.
- **MCP server** (`easa-erules-mcp`, optional `[mcp]` extra) exposing
  `list_regulations`, `regulation_info`, `extract_rule`, `query_regulation`,
  `rule_references` and `fetch_regulation` over stdio.
- **FAA adapter** for 14 CFR via the public eCFR API, with six catalogued parts
  (`far-21`, `far-23`, `far-25`, `far-27`, `far-43`, `far-91`). Produces the same
  AST, so `extract` / `query` / `refs` work unchanged.
- **`easa_erules.api`** — front-end-independent operations shared by the CLI and
  the MCP server, so both return identical results.
- **Scope guardrail** in all four skill adapters: this is an EASA source and is
  not a substitute for the FAA certification basis; `no_match` is not evidence
  that a requirement does not exist.
- **Catalog health workflow** (`catalog-health.yml` + `scripts/catalog_health.py`)
  probing all 18 entries weekly and reporting drift as an artifact, without
  failing the build.
- `docs/STATUS.md` (moved out of the README) and `docs/LEGAL-REVIEW.md`.

## [0.1.2] - 2026-08-09

### Fixed
- Packaging: require setuptools≥77; resolve `project.license-files` vs `tool.setuptools.license-files` conflict that broke CI install and PyPI build on the v0.1.1 tag.

## [0.1.1] - 2026-08-09

### Added
- **Designation quality:** robust extract/normalize for `CS-VLA.1`, `CS 23.2000` → `CS-23.2000`, `AMC VLA 21(c)`, `AMC1 23.2000` → `AMC1 CS-23.2000`, GM variants; first-line / export-title based (no full-body false positives).
- **Real-doc metadata:** parse official `erules-export` customXml (topics by `sdt-id`, `ERulesId`, TypeOfContent, RegulatorySource, ParentIR, …) plus `docProps/core.xml` / app properties.
- **CI:** `.github/workflows/ci.yml` (pytest + ruff); `.github/workflows/live-smoke.yml` (manual/weekly `cs-vla` + `cs-25` network smoke).
- **Docs:** `examples/agent-cookbook.md`, `docs/MANUAL.md` (full user/agent manual).
- **Adapters scaffold:** `easa_erules.adapters` with production EASA adapter and FAA/ASTM stubs.
- **PyPI packaging:** project classifiers/URLs, `MANIFEST.in`, publish workflow (Trusted Publishing), README badges, `docs/PUBLISHING.md`.
- Tests: `test_designation.py`, `test_export_metadata.py`; live parametrized smokes for `cs-vla` / `cs-25`.

### Fixed
- Duplicate `erules_id` noise on real CS-VLA/CS-23 (unique export ERulesIds; designations no longer collapse to bare `CS-VLA` / `CS-23`).
- Parenthetical AMC designations (`AMC VLA 21(c)` vs truncated `AMC VLA 21`).
- Corrupted MIT license warranty clause (GitHub SPDX recognition).

### Changed
- Drop unused direct `pydantic` dependency (leaner install).

## [0.1.0] - 2026-08-08

### Added
- Initial project scaffolding.
- Milestone 1: EASA XML / Flat OPC package reader, EASA Parser, Canonical Regulation AST, Markdown Renderer, CLI (`inspect`, `convert`).
- Milestone 2: Inline formatting, lists, hyperlinks scaffolding, internal reference model.
- Milestone 3: Asset extraction and image parsing.
- Milestone 4: Validation framework skeleton and conversion report.
- Milestone 6: Real validation package (`structure`, `links`, `assets`, `output`, `report`), richer `conversion-report.json`, source topic-count check, golden tests under `tests/golden/`.
- Milestone 7: YAML source catalog (`sources/easa.yaml`), `EasaSourceResolver` (landing-page discovery), `fetch` CLI with cache + sha256 metadata, unified path/doc-id resolution for convert/inspect/extract.
- Milestone 8: Local SQLite FTS5 search (`search/` indexer + query), `query` CLI with JSON output, index invalidation on source SHA / parser version.
- Milestone 9: HTML renderer, `refs` cross-reference graph CLI, AST normalize pipeline, LLM skill adapters, optional real-sample smoke tests.
- Milestone 10: English README + status re-evaluation; expanded registry (cs-25/27/29, cs-e/p/etso, part-21, uas); real CS-VLA/CS-23 samples; table colspan/rowspan HTML + nested tables; header-row parsing fix.

### Fixed (Milestone 5)
- `extract` CLI no longer crashes (`parse_easa_document` import).
- ZIP/DOCX package relationships load from `word/_rels/document.xml.rels` (OPC convention).
- Part path resolution handles relative relationship targets (`media/…`, `../media/…`).
- `convert -o` writes binary assets, `document.json`, and `metadata.yaml`.
- Markdown YAML frontmatter is fenced with `---` and uses stable `erules_id` / designation IDs.
- Topic nested EASA metadata maps camelCase XML names to model fields (no longer empty in frontmatter).
- Deterministic AST node IDs (no random UUIDs).
- Plain-text internal regulatory references detected and resolved when possible.
- Rule-based figure asset names (`cs-test-400-fig-01.png`).
- `info` resolves registry aliases (`vla`, `csvla`, `CS23`, …).
- Conversion report counts topics; validate flags missing image files.
- Dependency fix: replace non-existent `typer[all]` with `typer` + `rich`.
