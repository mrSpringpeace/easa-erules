"""Unit tests for regulatory designation extraction and normalization."""

from __future__ import annotations

import pytest

from easa_erules.util.slugify import (
    extract_designation,
    extract_designation_from_lines,
    extract_ed_decision,
    normalize_designation,
)


@pytest.mark.parametrize(
    "text,expected",
    [
        ("CS-VLA 1 Applicability", "CS-VLA.1"),
        ("CS-VLA.303 Factor of safety", "CS-VLA.303"),
        ("CS 23.2000 Applicability and definitions", "CS-23.2000"),
        ("CS-23.2100 Mass and centre of gravity", "CS-23.2100"),
        ("AMC VLA 1 Applicability (Interpretative Material)", "AMC VLA 1"),
        ("AMC VLA 21(c) Proof of compliance", "AMC VLA 21(c)"),
        ("AMC VLA 21(d) Proof of compliance", "AMC VLA 21(d)"),
        ("AMC1 23.2000 Applicability", "AMC1 CS-23.2000"),
        ("GM1 23.2010 Accepted means of compliance", "GM1 CS-23.2010"),
        ("AMC1 CS-TEST.300", "AMC1 CS-TEST.300"),
        ("GM2 CS 23.2010 text", "GM2 CS-23.2010"),
    ],
)
def test_extract_designation_full(text: str, expected: str):
    assert extract_designation(text, require_number=True) == expected


def test_require_number_rejects_bare_document_code():
    assert extract_designation("CS-VLA is considered applicable", require_number=True) == ""
    assert extract_designation("CS-VLA is considered applicable", require_number=False) == "CS-VLA"


def test_preamble_and_toc_do_not_false_positive():
    toc = r'TOC \o "1-3" \h \z Heading 1 AMC CS related'
    assert extract_designation(toc, require_number=True) == ""
    preamble = "Preamble ED Decision 2009/003/R Amendment 1 CS-VLA 783 Amended"
    # Designation must be at the start of the title line
    assert extract_designation(preamble, require_number=True) == ""


def test_extract_from_lines_prefers_numbered():
    lines = [
        "Incorporated amendments",
        "CS-VLA 1 Applicability",
        "ED Decision 2003/18/RM",
    ]
    assert extract_designation_from_lines(lines) == "CS-VLA.1"


def test_normalize_designation_spacing():
    assert normalize_designation("CS 23.2210") == "CS-23.2210"
    assert normalize_designation("CS-VLA 1") == "CS-VLA.1"
    assert normalize_designation("AMC1  23.2100") == "AMC1 CS-23.2100"


def test_extract_ed_decision():
    assert extract_ed_decision("ED Decision 2003/18/RM") == "ED Decision 2003/18/RM"
    assert extract_ed_decision("See ED Decision 2017/013/R for details") == "ED Decision 2017/013/R"
    assert extract_ed_decision("No decision here") == ""


# --- CS-ETSO --------------------------------------------------------------------
# Titles as printed in CS-ETSO Amendment 17 (EAR XML generated 2026-10-15,
# fetched 2026-11-06). Of its 284 requirement topics, 277 carry an ETSO number or
# "Appendix N to <ETSO number>"; the other 7 are the two Subpart headings and
# five "FAA Standard associated with ETSO-…" texts, which are not designations.


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("ETSO-C1e", "ETSO-C1e"),
        ("ETSO-2C521", "ETSO-2C521"),
        ("ETSO-C44c A1", "ETSO-C44c A1"),  # A1: first amendment of ETSO-C44c
        ("Appendix 1 to ETSO-C6e – Modification to MPS for Direction Instrument", "Appendix 1 to ETSO-C6e"),
        ("Appendix 1.2 to ETSO-C153a – Integrated Modular Avionics (IMA)", "Appendix 1.2 to ETSO-C153a"),
        ("APPENDIX 1 TO ETSO-C100c – MPS FOR AVIATION CHILD SAFETY DEVICE", "Appendix 1 to ETSO-C100c"),
        # Irregular as published; the number is kept, never "corrected":
        ("ETSO-72c", "ETSO-72c"),
        ("ETSO-C2C512", "ETSO-C2C512"),
        ("Appendix 2 to ETSO C-199 A1 – Test Requirements", "Appendix 2 to ETSO C-199 A1"),
        ("Appendix1 to ETSO-C76b Minimum Performance Standard (MPS) for Fuel Drain Valves", "Appendix 1 to ETSO-C76b"),
    ],
)
def test_etso_designations(title: str, expected: str):
    assert extract_designation(title, require_number=True) == expected


@pytest.mark.parametrize(
    "title",
    [
        "FAA Standard associated with ETSO-C73",
        "SUBPART B – LIST OF ETSOs",
        "ETSO Authorisation",  # no digit: not a number
        "ETSO-CA",
        "European Technical Standard Order (ETSO) authorisations",
    ],
)
def test_etso_non_designations(title: str):
    assert extract_designation(title, require_number=True) == ""


# Headings that had no designation before 0.6.0 (143 topics across UAS, CS-VLA,
# CS-22 and CS-LSA, seen 2026-12-08). Titles copied from the EAR exports.
@pytest.mark.parametrize(
    "title,expected",
    [
        ("GM1 AMC1 Article 11 Rules for conducting an operational risk assessment", "GM1 AMC1 Article 11"),
        ("Annex A to AMC1 Article 11", "Annex A to AMC1 Article 11"),
        ("Annex C to AMC1 to Article 11", "Annex C to AMC1 to Article 11"),
        ("AMC1bis Article 11 Rules for conducting an operational risk assessment", "AMC1bis Article 11"),
        ("AMC1 Article 12(2)(a) Authorising operations", "AMC1 Article 12(2)(a)"),
        ("GM1 to AMC1 Article 14(6) Registration of UAS operators", "GM1 to AMC1 Article 14(6)"),
        ("GM1 Article 16(2)(b)(iii)  UAS operations in the framework", "GM1 Article 16(2)(b)(iii)"),
        ("GM1 Article 1  Subject matter", "GM1 Article 1"),
        ("Article 11 - Rules for conducting an operational risk assessment", "Article 11"),
        ("GM1 UAS.OPEN.010  General provisions", "GM1 UAS.OPEN.010"),
        ("UAS.OPEN.010 General provisions", "UAS.OPEN.010"),
        ("AMC1 UAS.OPEN.020(1) and (2)  UAS operations in subcategory A1", "AMC1 UAS.OPEN.020(1) and (2)"),
        (
            "AMC1 UAS.OPEN.020(5)(c) and (d), UAS.OPEN.030(3) and UAS.OPEN.040(4)(c),(d) and (e)  UAS operations",
            "AMC1 UAS.OPEN.020(5)(c) and (d), UAS.OPEN.030(3) and UAS.OPEN.040(4)(c),(d) and (e)",
        ),
        (
            "AMC1 UAS.STS-01.030(1)&(3) and UAS.STS-02.030(1)&(3) Responsibilities of the UAS operator",
            "AMC1 UAS.STS-01.030(1)&(3) and UAS.STS-02.030(1)&(3)",
        ),
        # the second rule follows the title: only the first is the designation
        (
            "AMC1 UAS.STS-01.020(1)(e)(i) UAS operations in STS-01 and UAS.STS-02.020(7)(a) UAS operations",
            "AMC1 UAS.STS-01.020(1)(e)(i)",
        ),
        ("GM1 Appendix 2 Operational declaration", "GM1 Appendix 2"),
        ("AMC VLA 1587(a)(4) Performance information", "AMC VLA 1587(a)(4)"),
        ("AMC 22.151(c)(3)  Aerotowing", "AMC CS-22.151(c)(3)"),
        ("AMC 22 - Appendix K paragraph 1.1", "AMC 22 - Appendix K paragraph 1.1"),
        ("Appendix I – Self-sustaining powered sailplanes", "Appendix I"),
        ("Appendix C Basic Landing Conditions", "Appendix C"),
        ("AMC1 LSA.5 Applicability", "AMC1 CS-LSA.5"),
        ("AMC1 to ASTM F2245-12d Sub-chapter 6.2 Materials", "AMC1 to ASTM F2245-12d Sub-chapter 6.2"),
        ("AMC1 to ASTM F2245-12d Annex A1.1 Applicability", "AMC1 to ASTM F2245-12d Annex A1.1"),
    ],
)
def test_named_designations(title: str, expected: str):
    assert extract_designation(title, require_number=True) == expected


@pytest.mark.parametrize(
    "title",
    [
        "A1 General",  # only under its own appendix: see test_appendix_items
        "Article on the subject",
        "Appendixes to this document",
        "Annex to the Decision",
    ],
)
def test_named_non_designations(title: str):
    assert extract_designation(title, require_number=True) == ""


def test_normalize_keeps_printed_words():
    assert normalize_designation("GM1 Article 2(3)") == "GM1 Article 2(3)"
    assert normalize_designation("GM1 Appendix 2") == "GM1 Appendix 2"
    assert normalize_designation("AMC1 LSA.5") == "AMC1 CS-LSA.5"
    assert normalize_designation("AMC1 UAS.OPEN.010") == "AMC1 UAS.OPEN.010"
    assert normalize_designation("AMC VLA 21(c)") == "AMC VLA 21(c)"


def test_appendix_items():
    from easa_erules.model import RegulationDocument, RegulationSection
    from easa_erules.parser.document import designate_appendix_items

    doc = RegulationDocument()
    titles = [
        ("", "B1 Something before any appendix"),
        ("Appendix A", "Appendix A Simplified Design Load Criteria"),
        ("", "A1 General"),
        ("", "B1 Wrong letter"),
        ("", "A7 Flight loads"),
        ("CS-VLA.1", "CS-VLA 1 Applicability"),
        ("", "A9 After a designated topic"),
    ]
    for designation, title in titles:
        doc.add_child(RegulationSection(designation=designation, title=title))
    assert designate_appendix_items(doc) == 2
    assert [c.designation for c in doc.children] == [
        "", "Appendix A", "A1", "", "A7", "CS-VLA.1", "",
    ]


# Part 21 headings as printed in the EAR exports of October 2022, July 2024 and
# November 2025. Before this, most had no designation, "AMC No 1 to …" became
# "AMC NO 1" and "GM 21.2" became "GM CS-21.2".
@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("21.A.91 Classification of changes to a type certificate", "21.A.91"),
        ("21L.A.1 Scope", "21L.A.1"),
        ("21.1. Competent authority", "21.1"),
        ("21.A.3A Failures, malfunctions and defects", "21.A.3A"),
        ("21.B.100 Level of involvement", "21.B.100"),
        ("GM1 21L.A.63 Classification of changes", "GM1 21L.A.63"),
        ("GM 21.2 Scope", "GM 21.2"),
        ("GM1 21.1(e) Competent authority", "GM1 21.1(e)"),
        ("AMC 21.A.3B(b) Defect correction", "AMC 21.A.3B(b)"),
        ("AMC No 1 to 21.A.3A(a) Collection, investigation", "AMC No 1 to 21.A.3A(a)"),
        ("GM No. 2 to 21.A.239(a) Design assurance system", "GM No. 2 to 21.A.239(a)"),
        ("AMC No 1 to 21.A.133(b) and (c) Eligibility", "AMC No 1 to 21.A.133(b) and (c)"),
        (
            "AMC No 1 to 21.A.263(c)(5), (8) and (9) Scope and criteria",
            "AMC No 1 to 21.A.263(c)(5), (8) and (9)",
        ),
        ("AMC1 21.A.5 (d) & (e) Record-keeping", "AMC1 21.A.5 (d) & (e)"),
        (
            "GM1 21.A.149 and 21.A.249 Transferability",
            "GM1 21.A.149 and 21.A.249",
        ),
        (
            "AMC-ELA No 1 to 21.A.165(a);(b) Obligations of the holder",
            "AMC-ELA No 1 to 21.A.165(a);(b)",
        ),
        ("AMC-ELA1 to 21.A.263 Privileges and AMC-ELA1 to 21.A.265(h)", "AMC-ELA1 to 21.A.263"),
        ("Appendix A to AMC 21.A.15(b) Means of compliance codes", "Appendix A to AMC 21.A.15(b)"),
        ("Appendix A to GM1 21L.A.63 Classification", "Appendix A to GM1 21L.A.63"),
        ("Appendix B to point 21L.A.103 Classification", "Appendix B to point 21L.A.103"),
        ("AMC No 1 to Appendix XII \u2013 Training courses", "AMC No 1 to Appendix XII"),
        ("GM No 3 to Appendix XII. Demonstration of compliance", "GM No 3 to Appendix XII"),
    ],
)
def test_part_21_designations(title: str, expected: str):
    assert extract_designation(title, require_number=True) == expected


@pytest.mark.parametrize(
    "title",
    [
        # Printed the same way in Air Ops and Continuing Airworthiness, which
        # keep no designation for them.
        "GM1 Annex I Definitions",
        "GM to Appendix I to Part-M \u2013 Continuing airworthiness",
        "21st century aircraft",
        "210 kg",
    ],
)
def test_part_21_non_designations(title: str):
    assert extract_designation(title, require_number=True) == ""


def test_normalize_keeps_part_21_points():
    assert normalize_designation("GM 21.2") == "GM 21.2"
    assert normalize_designation("GM1  21.1(e)") == "GM1 21.1(e)"
    assert normalize_designation("AMC No 1 to 21.A.3A(a)") == "AMC No 1 to 21.A.3A(a)"
    # Unchanged outside Part 21 (CS-27 prints "AMC No 1 to CS 27.351").
    assert normalize_designation("AMC No 1") == "AMC NO 1"
    assert normalize_designation("AMC 22.21") == "AMC CS-22.21"


def test_part_21_lookup_by_printed_designation():
    from easa_erules.api import find_rules
    from easa_erules.model import GuidanceNode, RegulationDocument, RegulationRequirement

    doc = RegulationDocument()
    for node in (
        RegulationRequirement(designation="21.A.91", title="21.A.91 Classification"),
        GuidanceNode(designation="GM1 21L.A.63", title="GM1 21L.A.63 Classification"),
        GuidanceNode(designation="GM 21.2", title="GM 21.2 Scope"),
    ):
        doc.add_child(node)
    assert [n.designation for n in find_rules(doc, "21.A.91")] == ["21.A.91"]
    assert [n.designation for n in find_rules(doc, "GM1 21L.A.63")] == ["GM1 21L.A.63"]
    assert [n.designation for n in find_rules(doc, "gm 21.2")] == ["GM 21.2"]
