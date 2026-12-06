import io
import unittest

from dashboard.build_dashboard import read_style_extract
from make_fixtures import extract_frame


class StyleExtractTest(unittest.TestCase):
    def test_reads_current_and_legacy_classification_headers(self):
        for suffix in (" ID", ""):
            with self.subTest(suffix=suffix):
                headers = ["Class Group", None, "Brand", "Supplier", None, "Clearance Cycle Label", "Style", None]
                headers += [name + suffix for name in ("Product Type", "Primary Colour", "Supplier Colour")]
                row = [1000, "Class Group", "Brand A", 4500000, "Supplier A", "Red", 100000000, "Style", "Dress", "Blue", "Navy"]
                workbook = io.BytesIO()
                extract_frame(headers, [row]).to_excel(workbook, engine="openpyxl", index=False, header=False)
                workbook.seek(0)

                styles = read_style_extract(workbook)

                self.assertEqual(styles[["cg", "Style", "pt", "Primary Colour", "Supplier Colour"]].iloc[0].tolist(),
                                 [1000, 100000000, "Dress", "Blue", "Navy"])
