"""Rebuild tests/fixtures/publication-history-subset.xml from a copy of EASA's file.

    python scripts/make_history_fixture.py publication-history.xml --retrieved 2026-11-30

Keeps every <file> whose EAR code (case-insensitive) belongs to a built-in
EASA catalog entry, plus EXTRA_CODES. Elements are copied unchanged; only the
browser <script> stubs, the other domains and indentation are dropped. After a
refresh, check the expected values in tests/test_history*.py against the new
copy by hand: they are read from the file, not computed by the code.
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path

from lxml import etree

from easa_erules.sources import list_sources

#: Codes kept although no catalog entry names them, and why.
EXTRA_CODES = {
    # Published as "03c2c2" once and "03C2C2" otherwise: the parser upper-cases.
    "03C2C2": "its code appears in lower case once",
}

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / "publication-history-subset.xml"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("source", type=Path, help="a downloaded publication-history.xml")
    ap.add_argument("--retrieved", required=True, help="date the copy was downloaded, YYYY-MM-DD")
    ap.add_argument("--output", type=Path, default=FIXTURE)
    args = ap.parse_args()

    raw = args.source.read_bytes()
    parser = etree.XMLParser(resolve_entities=False, no_network=True, load_dtd=False, remove_blank_text=True)
    root = etree.fromstring(raw, parser=parser)

    keep = {str(code).upper() for s in list_sources() if s.get("authority") == "EASA" for code in s.get("ear_codes") or []}
    keep |= set(EXTRA_CODES)

    out = etree.Element("XML")
    title = root.find("Title")
    if title is not None:
        out.append(title)
    kept = 0
    for domain in root.findall("Domain"):
        files = [f for f in domain.findall("file") if (f.findtext("fileName") or "")[:6].upper() in keep]
        if not files:
            continue
        new_domain = etree.SubElement(out, "Domain")
        new_domain.append(domain.find("Name"))
        new_domain.extend(files)
        kept += len(files)
    etree.indent(out, space="  ")

    extra = "; ".join(f"{code} ({why})" for code, why in sorted(EXTRA_CODES.items()))
    header = (
        "<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n"
        "<!-- Subset of https://www.easa.europa.eu/gcs/files/publication-history.xml\n"
        f"     retrieved {args.retrieved}, full file SHA-256\n"
        f"     {hashlib.sha256(raw).hexdigest()}. Kept: every <file> whose EAR code is in\n"
        f"     the built-in catalog, plus {extra}.\n"
        "     Built by scripts/make_history_fixture.py. Elements are copied unchanged;\n"
        "     only the browser <script> stubs, other domains and indentation differ.\n"
        "     Source: (c) EASA, reproduced with acknowledgement as permitted by the\n"
        "     EAR re-use notice. -->\n"
    )
    body = etree.tostring(out, encoding="unicode")
    args.output.write_text(header + body + "\n", encoding="utf-8", newline="\n")
    print(f"{kept} <file> elements written to {args.output}")


if __name__ == "__main__":
    main()
