"""Read a bounded, data-only Excel workbook locally, using only the standard library."""
from __future__ import annotations

from collections import namedtuple
import csv
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from io import StringIO
from pathlib import PurePosixPath
import os
import re
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
import zlib

from .ledger import (HEADER_ALIASES, IMPORT_FIELDS, KIND_ALIASES, UNIT_ALIASES, normal_period,
                     normal_text)

_MAX_FILE = 2 * 1024 * 1024
_MAX_EXPANDED = 8 * 1024 * 1024
_MAX_XML = 1024 * 1024
_MAX_PARTS = 128
_MAX_ROWS = 360
_MAX_SHARED = 4096
_MAX_TEXT = 128
_HEADER = IMPORT_FIELDS
_HEADERS = HEADER_ALIASES
_KINDS = KIND_ALIASES
_UNITS = UNIT_ALIASES
_COLUMNS = frozenset("ABCDE")
_SIX_PLACES = Decimal("0.000001")
_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/package/2006/relationships}"
_OFFICE_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
# Built-in *date* formats, not bare time or duration formats.
_DATE_STYLE_IDS = frozenset({14, 15, 16, 17, 22, 27, 28, 29, 30, 31, 34, 35, 36, 50, 51, 52, 53, 54, 55, 56, 57, 58})
_COORD = re.compile(r"([A-Z]{1,3})([1-9][0-9]{0,6})\Z")
_XML_DANGEROUS = re.compile(rb"<!\s*(?:doctype|entity)", re.IGNORECASE)
_EXTERNAL_TARGET = re.compile(r"^(?:[A-Za-z][A-Za-z0-9+.-]*:|//)")


XlsxTable = namedtuple("XlsxTable", "text rows columns")
XlsxTable.__doc__ = """Canonical CSV, its workbook row numbers and the letter of each field."""


class InvalidWorkbook(ValueError):
    """A workbook is invalid or exceeds the supported import format.

    Mirrors ledger.ImportRowError: ``code`` is the form error key, ``reason``
    a short code, ``row``/``column`` the workbook cell and ``field`` the
    ledger field of that column once the header is known.
    """

    def __init__(self, code="invalid_workbook", *, reason=None, row=None, column=None, field=None):
        super().__init__(code)
        self.code, self.reason, self.row = code, reason, row
        self.column, self.field = column, field


class _CellProblem(Exception):
    """A single cell cannot be used; _export adds its row and column."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _reject():
    raise InvalidWorkbook("invalid_workbook")


_normal = normal_text


def _xml(archive, name):
    info = archive.getinfo(name)
    if info.file_size > _MAX_XML:
        _reject()
    with archive.open(info) as stream:
        data = stream.read(_MAX_XML + 1)
    # ZIP parts are expected to be UTF-8 or another ASCII-compatible encoding.
    # Reject UTF-16/32 and DTD declarations before handing bytes to ElementTree.
    if len(data) > _MAX_XML or b"\0" in data or _XML_DANGEROUS.search(data):
        _reject()
    return ET.fromstring(data)


def _archive_parts(archive):
    infos = archive.infolist()
    if not infos or len(infos) > _MAX_PARTS:
        _reject()
    names = set()
    total = 0
    for info in infos:
        name = info.filename
        segments = name.rstrip("/").split("/")
        folded = name.casefold()
        if (
            not name or name in names or name != info.orig_filename
            or any(segment in ("", ".", "..") for segment in segments)
            or "\\" in name or ":" in name
            or info.flag_bits & 1
            or info.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
            or any(term in folded for term in ("vbaproject", "externallinks/", "macrosheets/", "activex/",
                                                         "embeddings/", "connections.xml", "querytables/"))
        ):
            _reject()
        total += info.file_size
        if total > _MAX_EXPANDED:
            _reject()
        names.add(name)
    return names


_REJECTED_RELATIONSHIPS = frozenset({"oleobject", "externallink", "externallinkpath", "connection", "connections",
                                     "querytable", "package", "vbaproject", "attachedtemplate", "control"})


def _relationships(archive, names):
    """Reject externally linked workbooks; never resolve relationship URLs.

    Cell hyperlinks (for example to the utility's web site) are the only
    external relationship allowed. Their targets are never read or opened.
    """
    workbook_rel = None
    for name in names:
        if not name.endswith(".rels"):
            continue
        root = _xml(archive, name)
        if root.tag != f"{_REL}Relationships":
            _reject()
        relations = {}
        for entry in root:
            target = entry.get("Target", "")
            ident = entry.get("Id")
            mode = entry.get("TargetMode", "Internal")
            kind = (entry.get("Type") or "").rsplit("/", 1)[-1].casefold()
            if entry.tag != f"{_REL}Relationship" or not ident or ident in relations or kind in _REJECTED_RELATIONSHIPS:
                _reject()
            if mode == "External" and kind == "hyperlink":
                relations[ident] = (entry.get("Type"), None)
                continue
            if mode != "Internal" or not target or _EXTERNAL_TARGET.match(target.strip()):
                _reject()
            relations[ident] = (entry.get("Type"), target)
        if name == "xl/_rels/workbook.xml.rels":
            workbook_rel = relations
    if workbook_rel is None:
        _reject()
    return workbook_rel


def _worksheet(archive, relations):
    root = _xml(archive, "xl/workbook.xml")
    if root.tag != f"{_NS}workbook":
        _reject()
    sheets = root.find(f"{_NS}sheets")
    if sheets is None:
        _reject()
    sheet = next((s for s in sheets if s.tag == f"{_NS}sheet" and s.get("state", "visible") == "visible"), None)
    if sheet is None:
        _reject()
    rel_type, target = relations.get(sheet.get(f"{{{_OFFICE_REL}}}id"), (None, ""))
    if rel_type != f"{_OFFICE_REL}/worksheet":
        _reject()
    path = target.lstrip("/") if target.startswith("/") else f"xl/{target}"
    if (
        not path.startswith("xl/worksheets/")
        or len(PurePosixPath(path).parts) != 3
        or not path.endswith(".xml")
    ):
        _reject()
    props = root.find(f"{_NS}workbookPr")
    date1904 = props is not None and props.get("date1904") in ("1", "true")
    sheet_root = _xml(archive, path)
    if sheet_root.tag != f"{_NS}worksheet":
        _reject()
    return sheet_root, date1904


def _string(element):
    if element is None:
        return ""
    # Standard simple and rich-text forms. Do not include phonetic annotations.
    parts = []
    for child in element:
        if child.tag == f"{_NS}t":
            parts.append(child.text or "")
        if child.tag == f"{_NS}r":
            parts.extend(node.text or "" for node in child.findall(f"{_NS}t"))
    text = "".join(parts).strip()
    if len(text) > _MAX_TEXT or any(ord(char) < 32 for char in text):
        raise _CellProblem("invalid_text")
    return text


def _shared_strings(archive, names):
    """Return the raw items; only strings used in columns A–E are validated."""
    if "xl/sharedStrings.xml" not in names:
        return []
    root = _xml(archive, "xl/sharedStrings.xml")
    if root.tag != f"{_NS}sst" or len(root) > _MAX_SHARED:
        _reject()
    return [item for item in root if item.tag == f"{_NS}si"]


def _date_styles(archive, names):
    if "xl/styles.xml" not in names:
        return set()
    root = _xml(archive, "xl/styles.xml")
    if root.tag != f"{_NS}styleSheet":
        _reject()
    custom_element = root.find(f"{_NS}numFmts")
    custom_dates = set()
    if custom_element is not None:
        for entry in custom_element.findall(f"{_NS}numFmt"):
            # Remove quoted/escaped literals, locales and color codes before
            # detecting a Gregorian year/day token. Bare months are ambiguous.
            code = re.sub(r'"[^"]*"|\\.|\[[^\]]*\]', "", entry.get("formatCode", "")).casefold()
            if re.search(r"y{2,4}|d{1,4}", code):
                custom_dates.add(entry.get("numFmtId"))
    style_list = root.find(f"{_NS}cellXfs")
    if style_list is None:
        return set()
    date_ids = {str(num) for num in _DATE_STYLE_IDS} | custom_dates
    return {str(idx) for idx, style in enumerate(style_list) if style.get("numFmtId") in date_ids}


def _typed_value(cell, strings):
    if cell.find(f"{_NS}f") is not None:
        raise _CellProblem("formula")
    cell_type = cell.get("t", "n")
    if cell_type == "inlineStr":
        return _string(cell.find(f"{_NS}is")), "text"
    value = (cell.findtext(f"{_NS}v") or "").strip()
    if len(value) > _MAX_TEXT or any(ord(char) < 32 for char in value):
        raise _CellProblem("invalid_text")
    if cell_type == "s":
        if not re.fullmatch(r"[0-9]{1,5}", value) or int(value) >= len(strings):
            _reject()
        return _string(strings[int(value)]), "text"
    if cell_type == "str":
        return value, "text"
    if cell_type not in ("n", "d"):
        raise _CellProblem("unsupported_cell")
    return value, cell_type


def _period(value, typ, style, date_styles, date1904):
    if typ == "text":
        period = normal_period(value)
        if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", period):
            return period
        raise _CellProblem("invalid_period")
    if typ == "d":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T00:00:00(?:\.0+)?)?", value):
            raise _CellProblem("invalid_period")
        try:
            return date.fromisoformat(value[:10]).isoformat()[:7]
        except ValueError as err:
            raise _CellProblem("invalid_period") from err
    if typ == "n" and style in date_styles and re.fullmatch(r"[0-9]{1,7}(?:\.0+)?", value):
        serial = int(Decimal(value))
        if date1904 and serial <= 2_957_003:
            return (date(1904, 1, 1) + timedelta(days=serial)).isoformat()[:7]
        if not date1904 and 1 <= serial <= 2_958_465 and serial != 60:
            # Excel's 1900 date system incorrectly treats 1900 as a leap year.
            epoch = date(1899, 12, 31) if serial < 60 else date(1899, 12, 30)
            return (epoch + timedelta(days=serial)).isoformat()[:7]
    raise _CellProblem("invalid_period")


def _amount(value, typ):
    if typ == "text":
        return value  # The ledger validates locale, precision, and amount limits.
    if typ == "n" and re.fullmatch(r"[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]{1,2})?", value):
        number = Decimal(value)
        if number.is_finite() and 0 <= number <= 1_000_000_000:
            # Excel stores binary doubles (224.67 may read 224.67000000000002).
            # Keep the 15 significant digits Excel shows, then the ledger's
            # six decimals; the review step shows the rounded value.
            if number:
                number = number.quantize(Decimal(1).scaleb(number.adjusted() - 14), rounding=ROUND_HALF_UP)
            number = number.quantize(_SIX_PLACES, rounding=ROUND_HALF_UP)
            text = format(number, "f")
            return text.rstrip("0").rstrip(".") if "." in text else text
    raise _CellProblem("invalid_amount")


def _export(sheet, strings, date_styles, date1904):
    data = sheet.find(f"{_NS}sheetData")
    if data is None:
        _reject()
    output = StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(_HEADER)
    fields = None
    letters = {}
    source_rows = []
    last_row = 0
    for row in data:
        row_number = row.get("r", "")
        if row.tag != f"{_NS}row" or not re.fullmatch(r"[1-9][0-9]{0,6}", row_number):
            _reject()
        if not last_row < int(row_number) <= 1_048_576:
            _reject()
        last_row = int(row_number)
        by_letter = dict(zip("ABCDE", fields)) if fields else {}

        def problem(reason, column, *, number=last_row, by_letter=by_letter):
            return InvalidWorkbook("import_cell", reason=reason, row=number,
                                   column=column, field=by_letter.get(column))

        cells = {}
        seen_cells = set()
        for cell in row:
            ref = _COORD.fullmatch(cell.get("r", ""))
            if cell.tag != f"{_NS}c" or not ref or ref[2] != row_number or ref[1] in seen_cells:
                _reject()
            seen_cells.add(ref[1])
            if ref[1] not in _COLUMNS:
                # Notes, formulas or other values beside the table are never read.
                continue
            try:
                value, typ = _typed_value(cell, strings)
            except _CellProblem as err:
                raise problem(err.reason, ref[1]) from None
            cells[ref[1]] = (value, typ, cell.get("s"))
        values = [cells.get(column, ("", "text", None)) for column in "ABCDE"]
        if not any(value for value, _, _ in values):
            continue
        if fields is None:
            fields = [_HEADERS.get(_normal(value)) for value, _, _ in values]
            if set(fields) != set(_HEADER):
                raise InvalidWorkbook("import_header", row=last_row)
            letters = {field: letter for letter, field in zip("ABCDE", fields)}
            continue
        if len(source_rows) >= _MAX_ROWS:
            raise InvalidWorkbook("import_row", reason="too_many_rows", row=last_row)
        for letter, (value, _, _) in zip("ABCDE", values):
            if not value:
                raise problem("empty", letter)
        cooked = dict(zip(fields, values, strict=True))
        kind = _KINDS.get(_normal(cooked["kind"][0]))
        if kind is None:
            raise problem("invalid_kind", letters["kind"])
        unit = _UNITS.get(_normal(cooked["unit"][0]))
        if unit is None:
            raise problem("invalid_unit", letters["unit"])
        month, typ, style = cooked["month"]
        try:
            period = _period(month, typ, style, date_styles, date1904)
        except _CellProblem as err:
            raise problem(err.reason, letters["month"]) from None
        amounts = []
        for key in ("consumption", "cost"):
            value, typ, style = cooked[key]
            if typ == "n" and style in date_styles:
                raise problem("date_amount", letters[key])
            try:
                amounts.append(_amount(value, typ))
            except _CellProblem as err:
                raise problem(err.reason, letters[key]) from None
        writer.writerow((kind, period, unit, *amounts))
        source_rows.append(last_row)
    if not source_rows or output.tell() > 65_536:
        _reject()
    return XlsxTable(output.getvalue(), source_rows, letters)


def parse_xlsx(path):
    """Return canonical ledger CSV from the first visible sheet; never write or fetch."""
    return read_xlsx(path).text


def read_xlsx(path):
    """Like parse_xlsx, with the workbook row of each record and field letters."""
    try:
        with open(path, "rb") as source:
            if os.fstat(source.fileno()).st_size > _MAX_FILE:
                _reject()
            with ZipFile(source) as archive:
                names = _archive_parts(archive)
                # Macro-enabled content types are rejected even if no binary
                # parts are present. The package is never extracted.
                content_types = _xml(archive, "[Content_Types].xml")
                if (content_types.tag != "{http://schemas.openxmlformats.org/package/2006/content-types}Types"
                        or any("macroenabled" in node.get("ContentType", "").casefold() for node in content_types)):
                    _reject()
                sheet, date1904 = _worksheet(archive, _relationships(archive, names))
                return _export(sheet, _shared_strings(archive, names), _date_styles(archive, names), date1904)
    except InvalidWorkbook:
        raise
    except (OSError, RuntimeError, NotImplementedError, BadZipFile, zlib.error, ET.ParseError,
            KeyError, ValueError, InvalidOperation, OverflowError, LookupError, EOFError) as err:
        raise InvalidWorkbook("invalid_workbook") from err
