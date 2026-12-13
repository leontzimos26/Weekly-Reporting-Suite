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


class SkuKeyTest(unittest.TestCase):
    """Cosmetics, Hardgoods and Marketplace & Services export SKU where Apparel has Style Colour: either is the key."""

    def test_style_data_keyed_on_sku(self):
        import pandas as pd
        headers = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle", "SKU", "SKU description", "Product Type",
                   "Primary Colour", "Supplier Colour"]
        row = [1500, "Brand C", "Supplier C", "No Clearance Cycle", "4400123", "Lipstick", "Lips", "Red", "Ruby"]
        workbook = io.BytesIO()
        pd.DataFrame([row], columns=headers).to_excel(workbook, engine="openpyxl", index=False)
        workbook.seek(0)
        styles = read_style_extract(workbook)
        self.assertEqual(styles.attrs["key_label"], "Style colour")
        self.assertEqual(styles[["cg", "Style", "Style DESC", "pt"]].iloc[0].tolist(), [1500, 4400123, "Lipstick", "Lips"])

    def test_asr_keyed_on_sku_not_on_the_sku_loc_count(self):
        import pandas as pd
        from dashboard.mfp import read_asr, ASR_COLS
        heads = ["Sku/Loc Count", "SKU", "Location", "", "Quintile", "Class Group"] + [h for _, h in ASR_COLS if h != "Sku/Loc Count"]
        rows = [[3, "4400123", 1, "Melbourne", "A", 1500] + [1] * (len(heads) - 6),
                [2, "4400123", 4, "Chadstone", "A", 1500] + [1] * (len(heads) - 6)]
        workbook = io.BytesIO()
        pd.DataFrame(rows, columns=heads).to_excel(workbook, engine="openpyxl", index=False)
        workbook.seek(0)
        _, asr, _ = read_asr(workbook, [{"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"}])
        self.assertEqual(asr["styles"]["code"], [4400123])
        self.assertEqual(sum(asr["sq"]["skuloc"]), 5)

    def test_upload_check_takes_sku(self):
        from dashboard.build_dashboard import upload_rules
        r = upload_rules()
        self.assertIn("Style Colour|SKU|Style", r["style"]["alt"][0]["cols"])
        self.assertEqual(r["asr"]["cols"][0], "Style|SKU")


class ClearanceCycleHeadingTest(unittest.TestCase):
    def test_upload_check_takes_clearance_cycle_label_id(self):
        from dashboard.build_dashboard import upload_rules, CYCLE_COLS
        self.assertIn("Clearance Cycle Label ID", CYCLE_COLS)
        for alt in upload_rules()["location"]["alt"]:
            cyc = next(c for c in alt["cols"] if "Clearance Cycle" in c)
            self.assertIn("Clearance Cycle Label ID", cyc.split("|"))
