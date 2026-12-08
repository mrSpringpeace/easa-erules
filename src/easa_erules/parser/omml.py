"""Word equations (Office MathML, ``m:oMath``) as one line of text.

The EAR publications write formulas as Word equations: CS-22 and CS-VLA
manoeuvre and gust load factors, UAS ground-risk tables. Skipping them left
paragraphs empty ("n = 1 ± …" became "") or cut a sentence ("VA may not be
less than VS √n" became "… less than VS , where"). An agent quoting such a
paragraph would quote a hole.

The output is a linear form close to UnicodeMath: a fraction is ``(a)/(b)``,
a subscript ``V_D``, a superscript ``x^2``, a root ``√(x)``. It keeps every
symbol of the source in reading order; it does not try to typeset.
"""

from __future__ import annotations

from lxml import etree

M = "http://schemas.openxmlformats.org/officeDocument/2006/math"


def _local(elem: etree._Element) -> str:
    return etree.QName(elem.tag).localname


def _ns(elem: etree._Element) -> str:
    return etree.QName(elem.tag).namespace or ""


def _child(elem: etree._Element, name: str) -> etree._Element | None:
    return elem.find(f"{{{M}}}{name}")


def _prop(elem: etree._Element, pr: str, name: str) -> str | None:
    """Value of ``<m:{pr}><m:{name} m:val=…/>``, or None when absent."""
    props = _child(elem, pr)
    if props is None:
        return None
    node = props.find(f"{{{M}}}{name}")
    if node is None:
        return None
    return node.get(f"{{{M}}}val", "")


def _group(text: str) -> str:
    """Parenthesise a multi-symbol operand so ``a/b`` stays unambiguous."""
    text = text.strip()
    if len(text) <= 1 or (text.startswith("(") and text.endswith(")")):
        return text
    return f"({text})"


def _part(elem: etree._Element, name: str) -> str:
    node = _child(elem, name)
    return linearize(node) if node is not None else ""


def linearize(elem: etree._Element) -> str:
    """One-line text of an OMML element and everything inside it."""
    name = _local(elem)

    if _ns(elem) != M:
        # Word runs (w:r) can sit inside an equation; take their text.
        if name == "t":
            return elem.text or ""
        return "".join(linearize(child) for child in elem)

    if name.endswith("Pr"):
        return ""
    if name == "t":
        return elem.text or ""
    if name == "f":
        return f"{_group(_part(elem, 'num'))}/{_group(_part(elem, 'den'))}"
    if name == "sSub":
        return f"{_part(elem, 'e')}_{_group(_part(elem, 'sub'))}"
    if name == "sSup":
        return f"{_part(elem, 'e')}^{_group(_part(elem, 'sup'))}"
    if name == "sSubSup":
        return (
            f"{_part(elem, 'e')}_{_group(_part(elem, 'sub'))}"
            f"^{_group(_part(elem, 'sup'))}"
        )
    if name == "sPre":
        return (
            f"_{_group(_part(elem, 'sub'))}^{_group(_part(elem, 'sup'))}"
            f"{_part(elem, 'e')}"
        )
    if name == "rad":
        degree = "" if _prop(elem, "radPr", "degHide") not in (None, "0", "off") else _part(elem, "deg")
        root = f"√({_part(elem, 'e')})"
        return f"({degree}){root}" if degree.strip() else root
    if name == "d":
        begin = _prop(elem, "dPr", "begChr")
        end = _prop(elem, "dPr", "endChr")
        sep = _prop(elem, "dPr", "sepChr")
        parts = [linearize(e) for e in elem.findall(f"{{{M}}}e")]
        return (
            ("(" if begin is None else begin)
            + ("|" if sep is None else sep).join(parts)
            + (")" if end is None else end)
        )
    if name == "nary":
        op = _prop(elem, "naryPr", "chr")
        op = "∫" if op is None else op
        sub, sup = _part(elem, "sub"), _part(elem, "sup")
        limits = (f"_{_group(sub)}" if sub else "") + (f"^{_group(sup)}" if sup else "")
        return f"{op}{limits} {_part(elem, 'e')}"
    if name == "func":
        return f"{_part(elem, 'fName')} {_part(elem, 'e')}"
    if name == "acc":
        accent = _prop(elem, "accPr", "chr")
        return _part(elem, "e") + ("̂" if accent is None else accent)
    if name == "bar":
        under = _prop(elem, "barPr", "pos") == "bot"
        return _part(elem, "e") + ("̲" if under else "̅")
    if name in ("limLow", "limUpp"):
        mark = "_" if name == "limLow" else "^"
        return f"{_part(elem, 'e')}{mark}{_group(_part(elem, 'lim'))}"
    if name == "eqArr":
        return "; ".join(linearize(e) for e in elem.findall(f"{{{M}}}e"))
    if name == "m":
        rows = []
        for row in elem.findall(f"{{{M}}}mr"):
            rows.append(", ".join(linearize(e) for e in row.findall(f"{{{M}}}e")))
        return "[" + "; ".join(rows) + "]"
    if name == "oMathPara":
        return " ".join(linearize(m) for m in elem.findall(f"{{{M}}}oMath"))

    # r, e, num, den, sub, sup, oMath, box, borderBox, groupChr, phant …:
    # their content in order.
    return "".join(linearize(child) for child in elem)
