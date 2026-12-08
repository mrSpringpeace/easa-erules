#!/usr/bin/env python3
"""Fail when a tracked file, file name or commit message names an internal term.

This repository is public. Names of employers, their aircraft, internal tools
and local paths must not reach it. The list of those names cannot live here,
because that would publish it, so it is read from outside the repository:

- the ``INTERNAL_TERMS`` environment variable (in CI, a repository secret), or
- a local ``.internal-terms`` file at the repository root (git-ignored).

Terms are separated by commas or new lines; ``#`` starts a comment. Matching
ignores case and accents and requires a whole word, so a term inside an
encoded blob does not count.

The report gives file and line only, never the term: CI logs are public.

    python scripts/check_internal_terms.py              # tree + file names + messages
    python scripts/check_internal_terms.py --no-history # skip commit messages

Exit 0 when clean or when no list is configured (a fork has no secret; the run
says so), 1 on a hit.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LOCAL_LIST = ROOT / ".internal-terms"


def fold(text: str) -> str:
    """Lower-case and drop accents, so 'Štěpán' and 'stepan' compare equal."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


def load_terms() -> list[str]:
    raw = os.environ.get("INTERNAL_TERMS", "")
    if not raw.strip() and LOCAL_LIST.is_file():
        raw = LOCAL_LIST.read_text(encoding="utf-8")
    terms = []
    for line in raw.splitlines():
        line = line.split("#", 1)[0]
        terms.extend(t.strip() for t in line.split(","))
    return sorted({fold(t) for t in terms if t})


def build_pattern(terms: list[str]) -> re.Pattern[str]:
    alternatives = "|".join(re.escape(t) for t in terms)
    return re.compile(rf"(?<![0-9a-z])(?:{alternatives})(?![0-9a-z])")


def git(*args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=ROOT, check=True, capture_output=True, text=True,
        encoding="utf-8", errors="replace",
    ).stdout


def scan(pattern: re.Pattern[str], history: bool) -> list[str]:
    hits: list[str] = []
    for name in git("ls-files", "-z").split("\0"):
        if not name:
            continue
        if pattern.search(fold(name)):
            hits.append(f"file name: {name}")
        path = ROOT / name
        if not path.is_file():
            continue
        data = path.read_bytes()
        if b"\0" in data[:8192]:
            continue  # binary
        text = data.decode("utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if pattern.search(fold(line)):
                hits.append(f"{name}:{number}")
    if history:
        log = git("log", "--all", "--format=%h%x00%an%x00%B%x01")
        for entry in log.split("\x01"):
            entry = entry.strip()
            if not entry:
                continue
            sha, _, message = entry.split("\0", 2)
            if pattern.search(fold(message)):
                hits.append(f"commit message: {sha}")
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--no-history", action="store_true", help="skip commit messages")
    args = parser.parse_args()

    terms = load_terms()
    if not terms:
        print("internal-terms: no list configured (INTERNAL_TERMS or .internal-terms); skipped")
        return 0
    hits = scan(build_pattern(terms), history=not args.no_history)
    if hits:
        print(f"internal-terms: {len(hits)} hit(s) of an internal term:")
        for hit in hits:
            print(f"  {hit}")
        return 1
    print(f"internal-terms: clean ({len(terms)} terms)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
