"""Writes the sample as an Excel file, with empty review columns to fill in. Only what this one file needs, so no library.
Texts are stored as texts: nothing in them can become a formula, and ids keep their leading zeros."""
from __future__ import annotations

import io
import re
import zipfile
from xml.sax.saxutils import escape

STATUS = ("Not Reviewed", "In Review", "Awaiting Information", "Follow-up Required", "Completed")
CONCLUSION = ("No Issue Identified", "Confirmed Exception", "Inconclusive", "Not Applicable")
REVIEW = ("Review Status", "Review Conclusion", "Comments")
IDS = ("Table ID", "Record ID")
CELL_LIMIT = 32_767
_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_HEAD = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
PLAIN, HEADER, REVIEW_HEADER, REVIEW_CELL, WRAPPED = range(5)


def workbook(table_id: str, columns: list[str], rows: list[tuple], about: list[tuple[str, str]]) -> bytes:
    """`columns` and `rows` start with the record id."""
    taken = {n.lower() for n in (*IDS, *REVIEW)}
    names = [f"{c} (result)" if c.lower() in taken else c for c in columns[1:]]
    header = [(n, HEADER) for n in (*IDS, *names)] + [(n, REVIEW_HEADER) for n in REVIEW]
    lines = [header] + [[(table_id, PLAIN), *((v, PLAIN) for v in row), (STATUS[0], REVIEW_CELL), (None, REVIEW_CELL), (None, REVIEW_CELL)] for row in rows]
    first = len(header) - len(REVIEW)
    widths = [min(42, max(12, *(len(str(line[i][0] or "")) + 2 for line in lines[:200]))) for i in range(first)] + [22, 22, 50]
    last = len(lines)
    lists = "".join(
        f'<dataValidation type="list" allowBlank="1" showErrorMessage="1" sqref="{_name(first + i)}2:{_name(first + i)}{last}"><formula1>"{",".join(options)}"</formula1></dataValidation>'
        for i, options in enumerate((STATUS, CONCLUSION)))
    sample = _sheet(lines, widths, f'<autoFilter ref="A1:{_name(len(header) - 1)}{last}"/><dataValidations count="2">{lists}</dataValidations>', frozen=True)
    info = _sheet([[(k, HEADER), (v, WRAPPED)] for k, v in about], [24, 90])
    files = {
        "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        + "".join(f'<Override PartName="/xl/{n}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.{t}+xml"/>' for n, t in
                  (("workbook", "sheet.main"), ("styles", "styles"), ("worksheets/sheet1", "worksheet"), ("worksheets/sheet2", "worksheet"))) + "</Types>",
        "_rels/.rels": _relations([("officeDocument", "xl/workbook.xml")]),
        "xl/_rels/workbook.xml.rels": _relations([("worksheet", "worksheets/sheet1.xml"), ("worksheet", "worksheets/sheet2.xml"), ("styles", "styles.xml")]),
        "xl/workbook.xml": f'<workbook xmlns="{_MAIN}" xmlns:r="{_REL}"><sheets><sheet name="Sample" sheetId="1" r:id="rId1"/><sheet name="About this sample" sheetId="2" r:id="rId2"/></sheets></workbook>',
        "xl/styles.xml": _STYLES, "xl/worksheets/sheet1.xml": sample, "xl/worksheets/sheet2.xml": info,
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as target:
        for name, content in files.items():
            target.writestr(name, _HEAD + content)
    return buffer.getvalue()


def _sheet(lines, widths: list[int], extra: str = "", frozen: bool = False) -> str:
    view = '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>' if frozen else ""
    cols = "".join(f'<col min="{i}" max="{i}" width="{w}" customWidth="1"/>' for i, w in enumerate(widths, start=1))
    rows = "".join(f'<row r="{r}">{"".join(_cell(f"{_name(c)}{r}", v, s) for c, (v, s) in enumerate(line))}</row>' for r, line in enumerate(lines, start=1))
    return f'<worksheet xmlns="{_MAIN}">{view}<cols>{cols}</cols><sheetData>{rows}</sheetData>{extra}</worksheet>'


def _cell(place: str, value, style: int) -> str:
    if value is None:
        return f'<c r="{place}" s="{style}"/>'
    # Excel keeps 15 digits: a longer whole number would silently change.
    if isinstance(value, (int, float)) and abs(value) < 1e15:
        return f'<c r="{place}" s="{style}"><v>{value!r}</v></c>'
    text = _INVALID.sub("", str(value))
    if len(text) > CELL_LIMIT:
        text = text[: CELL_LIMIT - 20] + " … (shortened)"
    return f'<c r="{place}" s="{style}" t="inlineStr"><is><t xml:space="preserve">{escape(text)}</t></is></c>'


def _name(index: int) -> str:
    name = ""
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _relations(items: list[tuple[str, str]]) -> str:
    return '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + "".join(
        f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>' for i, (kind, target) in enumerate(items, start=1)) + "</Relationships>"


def _style(font: int, fill: int, wrap: bool = False) -> str:
    return f'<xf numFmtId="0" fontId="{font}" fillId="{fill}" borderId="0" xfId="0" applyFont="1" applyFill="1" applyAlignment="1"><alignment vertical="top"{" wrapText=" + chr(34) + "1" + chr(34) if wrap else ""}/></xf>'


_STYLES = (
    f'<styleSheet xmlns="{_MAIN}"><fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
    '<fills count="5"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
    + "".join(f'<fill><patternFill patternType="solid"><fgColor rgb="FF{c}"/></patternFill></fill>' for c in ("E2E8F0", "FDE68A", "FFFBEB"))
    + '</fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
    f'<cellXfs count="5">{_style(0, 0)}{_style(1, 2)}{_style(1, 3)}{_style(0, 4, True)}{_style(0, 0, True)}</cellXfs></styleSheet>')
