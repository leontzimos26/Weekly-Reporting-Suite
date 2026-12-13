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

    def test_cube_export_with_headed_description_columns_reads_by_position(self):
        # the style colour cube export heads every column on row 3 (Class Group DESC, Supplier DESC, Style Colour ID, ...)
        headers = ["Class Group ID", "Class Group DESC", "Brand ID", "Supplier ID", "Supplier DESC", "Clearance Cycle Label ID",
                   "Style Colour ID", "Style Colour DESC", "Product Type ID", "Primary Colour ID", "Supplier Colour ID"]
        row = [1000, "Class Group", "Brand A", 4500000, "Supplier A", "No Clearance Cycle Label", "593670610", "Style", "Dress", "Blue", "Navy"]
        workbook = io.BytesIO()
        extract_frame(headers, [row]).to_excel(workbook, engine="openpyxl", index=False, header=False)
        workbook.seek(0)
        styles = read_style_extract(workbook)
        self.assertEqual(styles.attrs["key_label"], "Style colour")
        self.assertEqual(styles[["cg", "Brand", "Supplier", "Style", "Style DESC", "pt"]].iloc[0].tolist(),
                         [1000, "Brand A", "Supplier A", 593670610, "Style", "Dress"])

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


class ClearanceCycleTest(unittest.TestCase):
    def test_no_clearance_cycle_is_full_price_every_other_cycle_is_clearance(self):
        from dashboard.build_dashboard import cycle_colour, NO_COLOUR
        for v in ("No Clearance Cycle", "No Clearance Cycle Label", "No NCV"):
            self.assertEqual(cycle_colour(v), NO_COLOUR, v)
        for v in ("", None):  # a blank cycle is clearance
            self.assertEqual(cycle_colour(v), "(blank)")
        self.assertEqual(NO_COLOUR, "No clearance cycle")
        self.assertEqual(cycle_colour("Orange"), "Orange")
        self.assertEqual(cycle_colour("pink"), "Pink")
        self.assertEqual(cycle_colour("NCV OCT 2026-Orange"), "Orange")
