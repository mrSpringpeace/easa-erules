"""Utility functions for slugs and regulatory designations."""

from __future__ import annotations

import re
import unicodedata


def slugify(text: str, max_length: int = 100) -> str:
    """Convert text to URL-friendly slug."""
    text = unicodedata.normalize("NFKD", text)
    text = text.encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^\w\s-]", "", text)
    text = re.sub(r"[\s_]+", "-", text)
    text = re.sub(r"-+", "-", text)
    text = text.strip("-").lower()
    if len(text) > max_length:
        text = text[:max_length].rstrip("-")
    return text


def slugify_rule(designation: str) -> str:
    """Create slug for rule designation (e.g., CS-VLA.303 -> cs-vla-303)."""
    slug = designation.replace(".", "-").replace(" ", "-")
    return slug.lower()


def _clean_designation_text(text: str) -> str:
    """Normalize whitespace / non-breaking spaces for designation matching."""
    if not text:
        return ""
    text = text.replace("\xa0", " ").replace("\u00a0", " ")
    text = re.sub(r"\s+", " ", text.strip())
    return text


def normalize_designation(text: str) -> str:
    """Canonical spacing/hyphen form for designations and cross-refs.

    Examples:
      - ``CS 23.2000`` → ``CS-23.2000``
      - ``CS-VLA 1`` → ``CS-VLA.1``
      - ``AMC1  23.2100`` → ``AMC1 CS-23.2100``
      - ``AMC VLA 21(c)`` → ``AMC VLA 21(c)``
      - ``AMC1 LSA.5`` → ``AMC1 CS-LSA.5``
      - ``GM1 Article 2(3)`` → ``GM1 Article 2(3)``
      - ``GM 21.2`` → ``GM 21.2`` (a Part 21 point; there is no CS-21)
      - ``AMC No 1 to 21.A.3A(a)`` → ``AMC No 1 to 21.A.3A(a)``
    """
    text = _clean_designation_text(text)
    if not text:
        return ""

    # CS 23.xxx / CS-23.xxx → CS-23.xxx
    text = re.sub(r"\bCS\s+(\d)", r"CS-\1", text, flags=re.IGNORECASE)

    # CS-VLA 1 / CS VLA 1 → CS-VLA.1  (letter code + bare number; keep (c) suffix)
    text = re.sub(
        r"\b(CS)[-\s]?([A-Z]{2,12})\s+(\d+(?:\([a-z0-9]+\))?)",
        lambda m: f"CS-{m.group(2).upper()}.{m.group(3)}",
        text,
        flags=re.IGNORECASE,
    )

    # Ensure CS- prefix casing
    text = re.sub(r"\bcs-", "CS-", text, flags=re.IGNORECASE)

    # AMC1 23.xxx / AMC1 CS-23.xxx → AMC1 CS-23.xxx
    # Not "GM1 21.1": a Part 21 point, not a CS paragraph (there is no CS-21).
    text = re.sub(
        r"\b((?:AMC|GM)\d*)\s+(?!21L?\.)(?:CS-)?(\d+\.\d+(?:\([a-z0-9]+\))?)",
        lambda m: f"{m.group(1).upper()} CS-{m.group(2)}",
        text,
        flags=re.IGNORECASE,
    )

    # AMC1 LSA.5 → AMC1 CS-LSA.5 (letter code printed without "CS-")
    text = re.sub(
        r"\b((?:AMC|GM)\d*)\s+(?!UAS\.)([A-Z]{2,12})\.(\d)",
        lambda m: f"{m.group(1).upper()} CS-{m.group(2).upper()}.{m.group(3)}",
        text,
        flags=re.IGNORECASE,
    )

    # AMC VLA 1 / AMC1 VLA 21(c) — keep letter-code form, normalize spaces.
    # Not "GM1 Article 2", "GM1 Appendix 2" or "AMC No 1 to 21.A.3A(a)": words
    # keep their printed case. (CS-27 "AMC No 1 to CS 27.351" stays "AMC NO 1"
    # as before, outside Part 21.)
    text = re.sub(
        r"\b((?:AMC|GM)\d*)\s+(?!(?:article|annex|appendix|to)\b|no\s+\d+\s+to\s+(?:21L?\.|appendix\b))([A-Z]{2,12})\s+(\d+(?:\([a-z0-9]+\))?)",
        lambda m: f"{m.group(1).upper()} {m.group(2).upper()} {m.group(3)}",
        text,
        flags=re.IGNORECASE,
    )

    text = re.sub(r"-{2,}", "-", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


# End-of-token: avoid bare ``\b`` after ``)`` (``)`` is non-word, so ``(c) ``
# would fail a trailing ``\b`` and drop the parenthetical).
_TOK_END = r"(?=\s|$|[^\w.(])"

# Sub-paragraph markers after a number, any depth: (c), (c)(3), (a)(4)(ii).
_SUBS = r"(?:\([a-z0-9]+\))*"

# Patterns ordered from most specific to least. Applied only near the start of
# the candidate string so preamble/TOC blobs do not produce false positives.
_DESIGNATION_PATTERNS: list[re.Pattern[str]] = [
    # AMC VLA 21(c) / AMC VLA 1 / GM LSA 3
    re.compile(
        rf"^((?:AMC|GM)\d*)\s+([A-Z]{{2,12}})\s+(\d+{_SUBS}){_TOK_END}",
        re.IGNORECASE,
    ),
    # AMC1 CS-23.2000 / AMC1 23.2000 / GM2 CS 23.2010
    re.compile(
        rf"^((?:AMC|GM)\d*)\s+(?:CS[-\s]?)?(\d+\.\d+{_SUBS}){_TOK_END}",
        re.IGNORECASE,
    ),
    # AMC1 CS-VLA.303 / AMC CS-TEST.300
    re.compile(
        rf"^((?:AMC|GM)\d*)\s+(CS[-\s]?[A-Z]{{2,12}}(?:[.\s]\d+{_SUBS})?){_TOK_END}",
        re.IGNORECASE,
    ),
    # CS-VLA 1 / CS-VLA.303 / CS VLA 21(c)
    re.compile(
        rf"^(CS)[-\s]?([A-Z]{{2,12}})(?:[.\s]+(\d+{_SUBS}))?{_TOK_END}",
        re.IGNORECASE,
    ),
    # CS 23.2000 / CS-23.2000
    re.compile(
        rf"^(CS)[-\s]?(\d+\.\d+{_SUBS}){_TOK_END}",
        re.IGNORECASE,
    ),
]

# European Technical Standard Orders (CS-ETSO, Subpart B). Each ETSO is one
# topic titled with its number, an appendix is "Appendix N to <number>":
#
#   ETSO-C1e, ETSO-2C521, ETSO-C44c A1        (A1 = first amendment of the ETSO)
#   Appendix 1 to ETSO-C6e — <title>          Appendix 1.2 to ETSO-C153a — …
#
# The number is kept as EASA printed it, whitespace aside. CS-ETSO Amdt 17
# (generated 2026-10-15) prints four irregular ones, kept verbatim rather than
# guessed at: "ETSO-72c", "ETSO-C2C512", "ETSO C-199 A1" and "Appendix1 to".
# Only the frame words are normalised ("APPENDIX 1 TO" / "Appendix1 to" ->
# "Appendix 1 to"). The number token is case-sensitive: an ETSO suffix is a
# lowercase letter, everything before it is digits, capitals and hyphens, with
# at least one digit (so "ETSO Authorisation" or "ETSO-CA" is not a number).
_ETSO_NUMBER = r"ETSO[-\s](?=[0-9A-Z-]*\d)[0-9A-Z](?:[0-9A-Z-]*[0-9A-Z])?[a-z]?(?:\s+A\d+)?"
_ETSO_DESIGNATION = re.compile(rf"^({_ETSO_NUMBER}){_TOK_END}")
_ETSO_APPENDIX_DESIGNATION = re.compile(
    rf"^(?i:appendix)\s*(\d+(?:\.\d+)?)\s+(?i:to)\s+({_ETSO_NUMBER}){_TOK_END}"
)


def _extract_etso_designation(text: str) -> str:
    """ETSO number or "Appendix N to <ETSO number>" at the start of *text*, else ""."""
    appendix = _ETSO_APPENDIX_DESIGNATION.match(text)
    if appendix:
        return f"Appendix {appendix.group(1)} to {' '.join(appendix.group(2).split())}"
    number = _ETSO_DESIGNATION.match(text)
    if number:
        return " ".join(number.group(1).split())
    return ""


# Headings that are not "<code> <number>", seen in the EAR exports 2026-12-08
# (before this, 143 topics across UAS, CS-VLA, CS-22 and CS-LSA had no
# designation and could not be passed to extract):
#
#   GM1 AMC1 Article 11            GM1 to AMC1 Article 14(6)     AMC1bis Article 11
#   Annex C to AMC1 to Article 11  GM1 Article 16(2)(b)(iii)     AMC1 UAS.OPEN.020(1) and (2)
#   AMC1 UAS.STS-01.030(1)&(3) and UAS.STS-02.030(1)&(3)         GM1 Appendix 2
#   AMC1 to ASTM F2245-12d Sub-chapter 6.2                       AMC1 LSA.5
#   Appendix C Basic Landing Conditions                          Appendix I – Self-sustaining …
#
# These keep the printed form (whitespace aside): "Article", not "ARTICLE".
_GUIDE = r"(?:AMC|GM)\d*(?:bis)?"
_PARENS = r"\([a-z0-9]+\)(?:\s*&\s*\([a-z0-9]+\))*"  # (1)&(3) counts as one step
_UAS_RULE = rf"UAS\.[A-Z]+(?:-\d+)?\.\d+(?:{_PARENS})*"
_ARTICLE = rf"Article\s+\d+[a-z]?(?:{_PARENS})*"
# "… (c) and (d), UAS.OPEN.030(3) and UAS.OPEN.040(4)(c),(d) and (e)": the
# rules one AMC/GM covers, printed as one designation.
_MORE = rf"(?:(?:\s*,\s*|\s+and\s+|\s*&\s*)(?:and\s+)?(?:{_UAS_RULE}|(?:{_PARENS})+))*"
_NAMED_DESIGNATION = re.compile(
    rf"^((?:Annex\s+[A-Z]+\s+to\s+)?(?:{_GUIDE}\s+(?:to\s+)?)*"
    rf"(?:{_UAS_RULE}|{_ARTICLE}){_MORE}){_TOK_END}"
)
_GUIDE_APPENDIX = re.compile(rf"^((?:{_GUIDE}\s+(?:to\s+)?)+Appendix\s+\d+){_TOK_END}")
_ASTM_GUIDE = re.compile(
    rf"^({_GUIDE}\s+to\s+ASTM\s+F\d+(?:-\d+[a-z]?)?\s+"
    rf"(?:Sub-chapter|Section|Annex|Appendix|Table|Figure)\s+[A-Z]?\d+(?:\.\d+)*){_TOK_END}"
)
# AMC1 LSA.5 → AMC1 CS-LSA.5 (the CS-23 form "AMC1 CS-23.2000" with a letter code)
_GUIDE_DOTTED = re.compile(rf"^({_GUIDE})\s+([A-Z]{{2,12}})\.(\d+{_SUBS}){_TOK_END}")
_APPENDIX = re.compile(r"^(Appendix\s+(?:[A-Z]|[IVX]+|\d+))(?=\s|$|[-–—:.])")
# CS-22 "AMC 22 - Appendix K paragraph 1.1" (an AMC to an appendix paragraph).
# Without this the first body line "AMC 22.21 applies …" was taken instead.
_GUIDE_TO_APPENDIX = re.compile(
    rf"^({_GUIDE})\s+(\d+)\s*[-–—]\s*(Appendix\s+[A-Z]+(?:\s+paragraph\s+\d+(?:\.\d+)*)?){_TOK_END}"
)


# Part 21 (Regulation (EU) No 748/2012, Annex I and Annex Ib "Part 21 Light"),
# seen in the EAR exports of October 2022, July 2024 and November 2025. Before
# this, about nine in ten Part-21 topics had no designation, "AMC No 1 to …"
# became "AMC NO 1" dozens of times and "GM 21.2" became "GM CS-21.2":
#
#   21.A.91 Classification of changes …     21L.A.1 Scope        21.1. Competent …
#   GM1 21L.A.63 …                          AMC 21.A.3B(b) …     GM 21.2 Scope
#   AMC No 1 to 21.A.3A(a) …                GM No. 2 to 21.A.239(a) …
#   AMC-ELA No 1 to 21.A.165(a);(b) …       AMC-ELA1 to 21.A.263 Privileges …
#   AMC No 1 to 21.A.263(c)(5), (8) and (9) Scope and criteria
#   Appendix A to AMC 21.A.15(b) …          Appendix B to point 21L.A.103 …
#   AMC No 1 to Appendix XII …
#
# The printed form is kept, whitespace aside ("No." stays "No.").
# "AMC1 21.A.5 (d) & (e) Record-keeping" is printed with a space before "(d)".
_P21_POINT = rf"21L?\.(?:[A-Z]\.)?\d+[A-Z]?(?:\s?{_PARENS})*"
_P21_GUIDE = r"(?:AMC|GM)(?:-ELA)?\d*(?:\s+No\.?\s*\d+)?"
_P21_MORE = rf"(?:(?:\s*[,;]\s*|\s+and\s+|\s*&\s*)(?:and\s+)?(?:{_P21_POINT}|(?:{_PARENS})+))*"
# "21.1. Competent authority": a full stop may close the number.
_P21_END = r"(?=\.?(?:\s|$)|[^\w.(])"
_P21_DESIGNATION = re.compile(
    rf"^((?:Appendix\s+[A-Z]+\s+to\s+(?:point\s+|{_P21_GUIDE}\s+(?:to\s+)?)?"
    rf"|{_P21_GUIDE}\s+(?:to\s+)?)?{_P21_POINT}{_P21_MORE}){_P21_END}"
)
# Only the "No N to Appendix" form: "GM1 Annex I", "GM to Appendix I" and the
# like are printed the same way in Air Ops and Continuing Airworthiness, which
# this change leaves as they were.
_P21_GUIDE_TO_APPENDIX = re.compile(
    rf"^((?:AMC|GM)\s+No\.?\s*\d+\s+to\s+Appendix\s+[IVX]+){_P21_END}"
)


def _extract_named_designation(text: str) -> str:
    """Article, UAS.*, Part 21, Annex, ASTM-guide and appendix headings, else ""."""
    for pattern in (
        _NAMED_DESIGNATION,
        _P21_DESIGNATION,
        _P21_GUIDE_TO_APPENDIX,
        _GUIDE_APPENDIX,
        _ASTM_GUIDE,
    ):
        match = pattern.match(text)
        if match:
            return " ".join(match.group(1).split())
    to_appendix = _GUIDE_TO_APPENDIX.match(text)
    if to_appendix:
        appendix = " ".join(to_appendix.group(3).split())
        return f"{to_appendix.group(1)} {to_appendix.group(2)} - {appendix}"
    dotted = _GUIDE_DOTTED.match(text)
    if dotted:
        return f"{dotted.group(1)} CS-{dotted.group(2)}.{dotted.group(3)}"
    appendix_match = _APPENDIX.match(text)
    if appendix_match:
        return " ".join(appendix_match.group(1).split())
    return ""


def extract_designation(text: str, *, require_number: bool = False) -> str:
    """Extract a rule designation from the start of title/first-line text.

    Parameters
    ----------
    text:
        Title or first paragraph line (not a full topic body blob).
    require_number:
        If True, reject bare document codes such as ``CS-VLA`` / ``CS-23``
        without a paragraph number (reduces duplicate-id noise on preambles).
    """
    text = _clean_designation_text(text)
    if not text:
        return ""

    # Only consider the leading portion of a title line
    head = text[:120]

    etso = _extract_etso_designation(head)
    if etso:
        return etso

    named = _extract_named_designation(head)
    if named:
        return named

    for pattern in _DESIGNATION_PATTERNS:
        match = pattern.match(head)
        if not match:
            continue
        groups = match.groups()
        raw = match.group(0)

        # CS letter-code without number (group 3 empty on pattern 4)
        if (
            require_number
            and len(groups) >= 3
            and groups[0]
            and groups[0].upper() == "CS"
            and groups[1]
            and groups[1].isalpha()
            and not groups[2]
        ):
            continue

        # Bare CS-23 / CS-VLA without paragraph number when require_number
        if require_number and re.fullmatch(
            r"CS[-\s]?[A-Z0-9]+", raw.strip(), flags=re.IGNORECASE
        ):
            continue

        return normalize_designation(raw)

    return ""


def extract_designation_from_lines(lines: list[str]) -> str:
    """Try successive non-empty lines until a full designation is found."""
    for line in lines:
        des = extract_designation(line, require_number=True)
        if des:
            return des
        # Allow bare codes only if the whole line is essentially just the code
        des = extract_designation(line, require_number=False)
        if des and len(line.strip()) <= len(des) + 2:
            return des
    return ""


def extract_ed_decision(text: str) -> str:
    """Extract an ED Decision identifier from a line if present."""
    text = _clean_designation_text(text)
    match = re.search(
        r"\bED\s+Decision\s+\d{4}/\d+[A-Z]*(?:/[A-Z]+)?\b",
        text,
        re.IGNORECASE,
    )
    if match:
        return re.sub(r"\s+", " ", match.group(0)).strip()
    return ""
