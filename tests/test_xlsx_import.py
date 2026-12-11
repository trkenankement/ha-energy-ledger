"""Exercise offline Excel input with tiny locally generated OOXML fixtures."""
from datetime import date, datetime, timezone
import importlib.util
from pathlib import Path
import tempfile
import unittest
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile
from zoneinfo import ZoneInfo

BASE = Path(__file__).resolve().parents[1] / "custom_components/energy_ledger"


def load(name):
    spec = importlib.util.spec_from_file_location(name, BASE / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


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
              f'<Relationship Id="rId2" Type="{OFFICE}/hyperlink" Target="https://example.invalid/" TargetMode="External"/>'
              '</Relationships>'},
            {"xl/vbaProject.bin": b""},
            {"xl/embeddings/oleObject1.bin": b"unparsed"},
            {"xl/connections.xml": "<connections/>"},
        ]:
            self.write(data, parts=parts)
            with self.assertRaises(ValueError):
                xlsx.parse_xlsx(self.path)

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


if __name__ == "__main__":
    unittest.main()
