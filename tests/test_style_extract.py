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


class PlanLayoutTest(unittest.TestCase):
    def test_reads_the_bigquery_view_style_layout_by_name(self):
        headers = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle", "Style Colour", "Style Colour description", "Product Type",
                   "Primary Colour", "Supplier Colour"]
        row = [1000, "Brand A", "Supplier A", "No Clearance Cycle Label", "100000000-01", "Style", "Dress", "Blue", "Navy"]
        import pandas as pd
        workbook = io.BytesIO()
        pd.DataFrame([row], columns=headers).to_excel(workbook, engine="openpyxl", index=False)
        workbook.seek(0)
        styles = read_style_extract(workbook)
        self.assertEqual(styles.attrs["key_label"], "Style colour")
        self.assertEqual(styles[["cg", "Style", "Style DESC", "Supplier", "pt"]].iloc[0].tolist(),
                         [1000, "100000000-01", "Style", "Supplier A", "Dress"])

    def test_gm_departments_from_tpc(self):
        from dashboard.build_dashboard import gm_department
        self.assertEqual(gm_department("B15 Cosmetics"), "Cosmetics")
        self.assertEqual(gm_department("B40 - Menswear"), "Apparel")
        self.assertEqual(gm_department("B55 Entertainment"), "Hardgoods")
        self.assertEqual(gm_department("B78 MrktPlc Mirkl Cnc"), "Marketplace & Services")
        self.assertEqual(gm_department("B70 Concessions"), "Unmapped")
        self.assertEqual(gm_department("B70 Concessions", "Apparel"), "Apparel")
