import io
import unittest
import zipfile

from check_xlsx import check_xlsx_bytes


def workbook(cell):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        archive.writestr("xl/worksheets/sheet1.xml",
                         '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                         '<sheetData><row r="9">' + cell + '</row></sheetData></worksheet>')
    return data.getvalue()


class XlsxCellTests(unittest.TestCase):
    def test_rejects_runtime_diagnostic_as_excel_error(self):
        with self.assertRaisesRegex(AssertionError, "invalid Excel error cache"):
            check_xlsx_bytes(workbook('<c r="T9" t="e"><f>HYPERLINK("https://example.com","Apply")</f>'
                                      '<v>HYPERLINK is not implemented. linkLocation=https://example.com, friendlyName=Apply</v></c>'))

    def test_hyperlink_requires_matching_string_cache(self):
        for kind, value in (("e", "#NAME?"), ("str", "Wrong label")):
            with self.subTest(kind=kind), self.assertRaises(AssertionError):
                check_xlsx_bytes(workbook(f'<c r="T9" t="{kind}"><f>HYPERLINK("https://example.com","Apply")</f><v>{value}</v></c>'))
        check_xlsx_bytes(workbook('<c r="T9" t="str"><f>HYPERLINK("https://example.com?a=1&amp;b=2","Apply")</f><v>Apply</v></c>'))

    def test_numeric_and_summary_caches(self):
        check_xlsx_bytes(workbook('<c r="A4" t="str"><f>COUNTA(D9:D5008)&amp;" jobs"</f><v>2 jobs</v></c>'
                                  '<c r="L9" t="n"><v>35000</v></c>'))
        with self.assertRaises(ValueError):
            check_xlsx_bytes(workbook('<c r="A4"><v>2 jobs</v></c>'))


if __name__ == "__main__":
    unittest.main()
