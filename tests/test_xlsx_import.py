"""Exercise offline Excel input with tiny locally generated OOXML fixtures."""
from datetime import date, datetime, timezone
import importlib
from pathlib import Path
import re
import sys
import tempfile
from types import ModuleType
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parents[1] / "custom_components/energy_ledger"


def load(name):
    # A bare package lets the relative ".ledger" import work without running
    # __init__.py, which needs Home Assistant.
    if "energy_ledger_offline" not in sys.modules:
        package = ModuleType("energy_ledger_offline")
        package.__path__ = [str(BASE)]
        sys.modules["energy_ledger_offline"] = package
    return importlib.import_module(f"energy_ledger_offline.{name}")


xlsx = load("xlsx_import")
ledger = load("ledger")
MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
REL = "http://schemas.openxmlformats.org/package/2006/relationships"
HEADER = ("kind", "month", "unit", "consumption", "cost")


def inline(ref, value):
    return f'<c r="{ref}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'


def row(number, values):
    cells = []
    for column, value in zip("ABCDE", values):
        ref = f"{column}{number}"
        cells.append(inline(ref, value) if isinstance(value, str)
                     else f'<c r="{ref}"{value[0]}>{value[1]}</c>')
    return f'<row r="{number}">{"".join(cells)}</row>'


class XlsxImportTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = Path(self.directory.name) / "faturalar.xlsx"

    def write(self, rows, *, parts=None, before="", date1904=False):
        entries = {
            "[Content_Types].xml": '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>',
            "xl/workbook.xml": f'<workbook xmlns="{MAIN}" xmlns:r="{OFFICE}">'
                               f'<workbookPr date1904="{int(date1904)}"/>'
                               '<sheets><sheet name="Faturalar" sheetId="1" r:id="rId1"/></sheets></workbook>',
            "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{REL}">'
                                          f'<Relationship Id="rId1" Type="{OFFICE}/worksheet" Target="worksheets/sheet1.xml"/>'
                                          '</Relationships>',
            "xl/worksheets/sheet1.xml": f'{before}<worksheet xmlns="{MAIN}"><sheetData>'
                                        f'{"".join(rows)}</sheetData></worksheet>',
        }
        entries.update(parts or {})
        with ZipFile(self.path, "w", compression=ZIP_DEFLATED) as book:
            for name, data in entries.items():
                book.writestr(name, data)
        return self.path

    def test_localized_worksheet_and_ledger_roundtrip(self):
        self.write([row(1, ("Fatura türü", "Dönem", "Tutar (TL)", "TÜKETİM", "Birim")),
                    row(2, ("Doğal Gaz", "2026-01", ("", "<v>351.0</v>"), "224,67", "KWH")),
                    row(3, ("Su", "2026-02", ("", "<v>3.96E2</v>"), ("", "<v>6</v>"), "m3"))])
        csv = xlsx.parse_xlsx(self.path)
        self.assertEqual(csv, "kind;month;unit;consumption;cost\ngas;2026-01;kWh;224,67;351\nwater;2026-02;m³;6;396\n")
        records = ledger.parse_import(csv, datetime(2026, 3, 1, tzinfo=timezone.utc), ZoneInfo("Europe/Istanbul"))
        self.assertEqual([rec["cost"] for rec in records], ["351", "396"])

    def test_shared_strings_and_date_styles(self):
        shared = f'<sst xmlns="{MAIN}"><si><t>Elektrik</t></si><si><t>kWh</t></si></sst>'
        styles = (f'<styleSheet xmlns="{MAIN}"><numFmts><numFmt numFmtId="164" formatCode="yyyy-mm"/>'
                  '</numFmts><cellXfs><xf numFmtId="0"/><xf numFmtId="164"/></cellXfs></styleSheet>')
        serial = (date(2026, 3, 25) - date(1899, 12, 30)).days
        self.write([row(1, HEADER),
                    row(2, ((' t="s"', '<v>0</v>'), (' s="1"', f'<v>{serial}</v>'),
                            (' t="s"', '<v>1</v>'), "123", "300")),
                    row(3, ("gas", (' t="d"', '<v>2026-04-06T00:00:00</v>'), "kWh", "4", "8"))],
                   parts={"xl/sharedStrings.xml": shared, "xl/styles.xml": styles})
        self.assertEqual(xlsx.parse_xlsx(self.path).splitlines()[1:],
                         ["electricity;2026-03;kWh;123;300", "gas;2026-04;kWh;4;8"])

    def test_1904_serial_and_blank_rows(self):
        styles = f'<styleSheet xmlns="{MAIN}"><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>'
        serial = (date(2026, 5, 1) - date(1904, 1, 1)).days
        self.write([row(1, HEADER), '<row r="2"/>',
                    row(4, ("water", (' s="1"', f'<v>{serial}</v>'), "m3", "2", "6"))],
                   parts={"xl/styles.xml": styles}, date1904=True)
        self.assertIn("water;2026-05;m³;2;6", xlsx.parse_xlsx(self.path))

    def assert_cell(self, reason, row_number, column, field):
        with self.assertRaises(xlsx.InvalidWorkbook) as raised:
            xlsx.parse_xlsx(self.path)
        err = raised.exception
        self.assertEqual((str(err), err.reason, err.row, err.column, err.field),
                         ("import_cell", reason, row_number, column, field))

    def test_requires_header_and_unambiguous_date(self):
        for values, reason, column in [(("gas", ("", "<v>45120</v>"), "kWh", "9", "120"), "invalid_period", "B"),
                                       (("gas", "03/04/2026", "kWh", "9", "120"), "invalid_period", "B"),
                                       (("gas", "2026-03", "", "9", "120"), "empty", "C")]:
            with self.subTest(values=values):
                self.write([row(1, HEADER), row(2, values)])
                self.assert_cell(reason, 2, column, dict(zip("ABCDE", HEADER))[column])
        self.write([row(1, ("kind", "month", "unit", "cost", "cost"))])
        with self.assertRaisesRegex(ValueError, "import_header") as raised:
            xlsx.parse_xlsx(self.path)
        self.assertEqual(raised.exception.row, 1)

    def test_cell_errors_name_row_and_column_in_workbook_order(self):
        header = ("Tutar", "Tür", "Dönem", "Birim", "Tüketim")
        self.write([row(3, header), row(4, ("10", "Elektrik", "2026-01", "kWh", "5")),
                    row(6, ("10", "Kömür", "2026-01", "kWh", "5"))])
        self.assert_cell("invalid_kind", 6, "B", "kind")
        self.write([row(3, header), row(4, ("10", "Su", "2026-01", "kWh", "5"))])
        with self.assertRaises(ValueError):  # Unit/kind mismatch is checked by the ledger.
            ledger.parse_import(xlsx.parse_xlsx(self.path), datetime(2026, 3, 1, tzinfo=timezone.utc),
                                ZoneInfo("Europe/Istanbul"))
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "1", "2")),
                    row(9, ("gas", "2026-02", "litre", "1", "2"))])
        self.assert_cell("invalid_unit", 9, "C", "unit")
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "1", ("", "<v>1</v><f>1</f>")))])
        self.assert_cell("formula", 2, "E", "cost")
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "1", (' t="b"', "<v>1</v>")))])
        self.assert_cell("unsupported_cell", 2, "E", "cost")
        styles = f'<styleSheet xmlns="{MAIN}"><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>'
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", (' s="1"', "<v>4</v>"), "2"))],
                   parts={"xl/styles.xml": styles})
        self.assert_cell("date_amount", 2, "D", "consumption")
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "1", ("", "<v>-1</v>")))])
        self.assert_cell("invalid_amount", 2, "E", "cost")

    def test_ledger_errors_report_the_workbook_row(self):
        self.write([row(1, HEADER), '<row r="2"/>', row(5, ("gas", "2026-01", "kWh", "1", "2")),
                    row(8, ("gas", "2026-01", "kWh", "1", "2,5"))])
        table = xlsx.read_xlsx(self.path)
        self.assertEqual((table.rows, table.columns["cost"]), ([5, 8], "E"))
        with self.assertRaises(ledger.ImportRowError) as raised:
            ledger.parse_import(table.text, datetime(2026, 3, 1, tzinfo=timezone.utc),
                                ZoneInfo("Europe/Istanbul"), source_rows=table.rows)
        self.assertEqual((str(raised.exception), raised.exception.reason, raised.exception.row),
                         ("import_row", "duplicate_record", 8))

    def test_rejects_formulas_even_with_cached_values(self):
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "11", ("", "<f>10+1</f><v>11</v>")))])
        with self.assertRaises(ValueError):
            xlsx.parse_xlsx(self.path)

    def test_declines_linked_or_macros_workbook(self):
        data = [row(1, HEADER), row(2, ("water", "2026-01", "m3", "1", "2"))]
        for parts in [
            {"xl/worksheets/_rels/sheet1.xml.rels": f'<Relationships xmlns="{REL}">'
              f'<Relationship Id="rId2" Type="{OFFICE}/externalLink" Target="https://example.invalid/x.xlsx" '
              'TargetMode="External"/></Relationships>'},
            {"xl/worksheets/_rels/sheet1.xml.rels": f'<Relationships xmlns="{REL}">'
              f'<Relationship Id="rId2" Type="{OFFICE}/oleObject" Target="https://example.invalid/" '
              'TargetMode="External"/></Relationships>'},
            {"xl/worksheets/_rels/sheet1.xml.rels": f'<Relationships xmlns="{REL}">'
              f'<Relationship Id="rId2" Type="{OFFICE}/image" Target="https://example.invalid/a.png" '
              'TargetMode="External"/></Relationships>'},
            {"xl/vbaProject.bin": b""},
            {"xl/embeddings/oleObject1.bin": b"unparsed"},
            {"xl/connections.xml": "<connections/>"},
        ]:
            self.write(data, parts=parts)
            with self.assertRaises(ValueError):
                xlsx.parse_xlsx(self.path)

    def test_hyperlinks_are_allowed_but_never_resolved(self):
        rels = (f'<Relationships xmlns="{REL}"><Relationship Id="rId2" Type="{OFFICE}/hyperlink" '
                'Target="https://example.invalid/fatura" TargetMode="External"/></Relationships>')
        self.write([row(1, HEADER), row(2, ("water", "2026-01", "m3", "1", "2"))],
                   parts={"xl/worksheets/_rels/sheet1.xml.rels": rels})
        self.assertEqual(xlsx.parse_xlsx(self.path).splitlines()[1:], ["water;2026-01;m³;1;2"])

    def test_cells_beside_the_table_are_ignored(self):
        long_note = "x" * 500
        shared = f'<sst xmlns="{MAIN}"><si><t>{long_note}</t></si><si><t>Su</t></si><si><t>a&#9;b</t></si></sst>'
        extra = ('<c r="F{n}" t="s"><v>0</v></c><c r="G{n}"><f>SUM(D2:D3)</f><v>3</v></c>'
                 '<c r="H{n}" t="b"><v>1</v></c><c r="I{n}" t="e"><v>#DIV/0!</v></c>')
        rows = [row(1, HEADER).replace("</row>", extra.format(n=1) + "</row>"),
                row(2, ((' t="s"', "<v>1</v>"), "2026-01", "m3", "1", "2")).replace(
                    "</row>", extra.format(n=2) + "</row>")]
        self.write(rows, parts={"xl/sharedStrings.xml": shared})
        self.assertEqual(xlsx.parse_xlsx(self.path).splitlines()[1:], ["water;2026-01;m³;1;2"])
        # Hidden characters inside the table are still rejected, naming the cell.
        self.write([row(1, HEADER), row(2, ("water", "2026-01", "m3", "1", (' t="s"', "<v>2</v>")))],
                   parts={"xl/sharedStrings.xml": shared})
        self.assert_cell("invalid_text", 2, "E", "cost")
        too_many = f'<sst xmlns="{MAIN}">' + "<si><t>x</t></si>" * 4097 + "</sst>"
        self.write([row(1, HEADER), row(2, ("water", "2026-01", "m3", "1", "2"))],
                   parts={"xl/sharedStrings.xml": too_many})
        with self.assertRaisesRegex(ValueError, "invalid_workbook"):
            xlsx.parse_xlsx(self.path)

    def test_binary_doubles_are_rounded_text_stays_strict(self):
        self.write([row(1, HEADER),
                    row(2, ("gas", "2026-01", "kWh", ("", "<v>224.67000000000002</v>"), ("", "<v>350.99999999999994</v>"))),
                    row(3, ("gas", "2026-02", "kWh", ("", "<v>0.1234565</v>"), ("", "<v>1E-7</v>"))),
                    row(4, ("gas", "2026-03", "kWh", ("", "<v>999999999.99999994</v>"), ("", "<v>12</v>")))])
        self.assertEqual(xlsx.parse_xlsx(self.path).splitlines()[1:],
                         ["gas;2026-01;kWh;224.67;351", "gas;2026-02;kWh;0.123457;0", "gas;2026-03;kWh;1000000000;12"])
        self.write([row(1, HEADER), row(2, ("gas", "2026-01", "kWh", "0.1234567", "1"))])
        with self.assertRaises(ValueError):
            ledger.parse_import(xlsx.parse_xlsx(self.path), datetime(2026, 3, 1, tzinfo=timezone.utc),
                                ZoneInfo("Europe/Istanbul"))

    def test_sm3_units_and_other_period_spellings(self):
        self.write([row(1, HEADER), row(2, ("Doğal Gaz", "2026/01", "Sm3", "1", "2")),
                    row(3, ("DOĞAL GAZ", "02.2026", "Sm³", "1", "2")),
                    row(4, ("gas", "2025/3", "sm3", "1", "2"))])
        self.assertEqual(xlsx.parse_xlsx(self.path).splitlines()[1:],
                         ["gas;2026-01;m³;1;2", "gas;2026-02;m³;1;2", "gas;2025-03;m³;1;2"])
        for period in ("13.2026", "2026.01", "2026/13", "01/2026"):
            with self.subTest(period=period):
                self.write([row(1, HEADER), row(2, ("gas", period, "m3", "1", "2"))])
                self.assert_cell("invalid_period", 2, "B", "month")

    def test_budgets_and_invalid_archive(self):
        self.path.write_bytes(b"not an Excel file")
        with self.assertRaises(ValueError):
            xlsx.parse_xlsx(self.path)
        self.write([row(1, HEADER)] + [row(i, ("water", "2026-01", "m3", "1", "2")) for i in range(2, 363)])
        with self.assertRaises(ValueError):
            xlsx.parse_xlsx(self.path)
        self.write([row(1, HEADER)], parts={"xl/worksheets/sheet1.xml": " " * (1024 * 1024 + 1)})
        with self.assertRaises(ValueError):
            xlsx.parse_xlsx(self.path)



class TemplateTests(unittest.TestCase):
    TEMPLATE = Path(__file__).resolve().parents[1] / "examples/fatura-sablonu.xlsx"

    def setUp(self):
        with ZipFile(self.TEMPLATE) as book:
            self.parts = {name: book.read(name) for name in book.namelist()}

    def test_package_is_consistent(self):
        types = self.parts["[Content_Types].xml"].decode()
        workbook = self.parts["xl/workbook.xml"].decode()
        rels = self.parts["xl/_rels/workbook.xml.rels"].decode()
        for name in ("xl/worksheets/sheet1.xml", "xl/worksheets/sheet2.xml"):
            self.assertIn(f'PartName="/{name}"', types)
            self.assertIn(f'Target="/{name}"', rels)
        for override in re.findall(r'PartName="/([^"]+)"', types):
            self.assertIn(override, self.parts)
        self.assertLess(workbook.index('name="Faturalar"'), workbook.index('name="Nasıl doldurulur"'))
        sheet = self.parts["xl/worksheets/sheet1.xml"].decode()
        self.assertIn("<is><t>Tutar (TL)</t></is>", sheet)
        self.assertEqual(xlsx._HEADERS[xlsx._normal("Tutar (TL)")], "cost")
        self.assertIn('sqref="A2:A361"><formula1>"Elektrik,Doğal Gaz,Su"</formula1>', sheet)
        self.assertIn('sqref="C2:C361"><formula1>"kWh,m³"</formula1>', sheet)
        for alias in ("Elektrik", "Doğal Gaz", "Su"):
            self.assertIn(xlsx._normal(alias), xlsx._KINDS)
        for alias in ("kWh", "m³"):
            self.assertIn(xlsx._normal(alias), xlsx._UNITS)

    def test_empty_template_imports_nothing_and_help_sheet_is_never_read(self):
        with self.assertRaisesRegex(ValueError, "invalid_workbook"):
            xlsx.parse_xlsx(self.TEMPLATE)

    def test_filled_template_roundtrip(self):
        sheet = self.parts["xl/worksheets/sheet1.xml"].decode()
        filled = {
            2: ("Doğal Gaz", "2026-01", "kWh", "2345.6", "1850.4"),
            3: ("Elektrik", "2026-01", "kWh", "210", "640.25"),
            4: ("Su", "2025/12", "m³", "6", "396"),
        }
        for number, (kind, month, unit, usage, cost) in filled.items():
            old = f'<row r="{number}"><c r="B{number}" s="2" t="n"></c><c r="D{number}" s="3"/><c r="E{number}" s="3"/></row>'
            self.assertIn(old, sheet)
            sheet = sheet.replace(old, f'<row r="{number}">{inline(f"A{number}", kind)}'
                                       f'<c r="B{number}" s="2" t="inlineStr"><is><t>{month}</t></is></c>'
                                       f'{inline(f"C{number}", unit)}<c r="D{number}" s="3"><v>{usage}</v></c>'
                                       f'<c r="E{number}" s="3"><v>{cost}</v></c></row>')
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "dolu.xlsx"
            with ZipFile(path, "w", compression=ZIP_DEFLATED) as book:
                for name, data in self.parts.items():
                    book.writestr(name, sheet if name == "xl/worksheets/sheet1.xml" else data)
            table = xlsx.read_xlsx(path)
        self.assertEqual(table.text.splitlines(), ["kind;month;unit;consumption;cost",
                                                   "gas;2026-01;kWh;2345.6;1850.4",
                                                   "electricity;2026-01;kWh;210;640.25",
                                                   "water;2025-12;m³;6;396"])
        self.assertEqual(table.rows, [2, 3, 4])
        records = ledger.parse_import(table.text, datetime(2026, 3, 1, tzinfo=timezone.utc),
                                      ZoneInfo("Europe/Istanbul"), source_rows=table.rows)
        self.assertEqual(len(records), 3)


if __name__ == "__main__":
    unittest.main()
