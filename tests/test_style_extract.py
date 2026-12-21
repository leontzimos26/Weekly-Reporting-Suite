import io
import os
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dashboard"))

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
        self.assertEqual(r["asr"]["alt"][0]["cols"][:2], ["Style Colour", "SKU"])  # ASR Sku list detail
        self.assertIn("SKU", r["asr"]["alt"][1]["cols"][0].split("|"))  # the older ASR OOS layouts


class ClearanceCycleHeadingTest(unittest.TestCase):
    def test_upload_check_takes_clearance_cycle_label_id(self):
        from dashboard.build_dashboard import upload_rules, CYCLE_COLS
        self.assertIn("Clearance Cycle Label ID", CYCLE_COLS)
        for alt in upload_rules()["location"]["alt"]:
            cyc = next(c for c in alt["cols"] if "Clearance Cycle" in c)
            self.assertIn("Clearance Cycle Label ID", cyc.split("|"))


class PlanUploadRulesTest(unittest.TestCase):
    """The Data refresh checks follow the BigQuery table plan (with Clearance Cycle and Style Colour / SKU)."""

    def test_style_view_needs_the_plan_columns(self):
        from dashboard.build_dashboard import upload_rules
        bq = upload_rules()["style"]["alt"][0]
        cyc = next(c for c in bq["cols"] if c.startswith("Clearance Cycle"))
        self.assertIn("Clearance Cycle Label ID", cyc.split("|"))
        self.assertIn("Avg Sales Un L4Wks", bq["cols"])
        opt = [o[0] for o in bq["opt"]]
        for want in ("Style Colour description", "Replen-Quintile", "Replenishment Ind"):
            self.assertTrue(any(want in o.split("|") for o in opt), want)

    def test_oos_location_needs_its_measures(self):
        from dashboard.build_dashboard import upload_rules
        bq, cube = upload_rules()["oos_loc"]["alt"]
        for c in ("Sku/Loc Count", "OOS Count", "SOH Un", "13 Wk Avg Gross Sales Un / Sku Loc"):
            self.assertIn(c, bq["cols"]); self.assertIn(c, cube["cols"])
        self.assertEqual(cube["row"], 2)
        self.assertIn("Brand ID", [o[0] for o in bq["opt"]])

    def test_promo_warns_without_event_description_or_mix(self):
        from dashboard.build_dashboard import upload_rules
        opt = [o[0] for o in upload_rules()["promo"]["opt"]]
        self.assertEqual(opt, ["Event Description", "perc_est_sales_mix_offer_to_event"])

    def test_style_view_reads_clearance_cycle_id(self):
        import io
        from dashboard.build_dashboard import read_style_extract
        heads = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle ID", "Style Colour", "Product Type", "Primary Colour", "Supplier Colour"]
        wb = io.BytesIO()
        pd.DataFrame([[1500, "B", "S", "No Clearance Cycle", "100 Red", "Tops", "Red", "Red"]], columns=heads).to_excel(wb, engine="openpyxl", index=False)
        wb.seek(0)
        self.assertEqual(read_style_extract(wb)["Clearance Cycle"].tolist(), ["No Clearance Cycle"])


class SkuJoinsStyleColourTest(unittest.TestCase):
    """One file can key some rows on Style Colour and others on SKU: the two join into one column, and so do the
    descriptions."""

    def test_style_data_joins_sku_to_style_colour(self):
        from dashboard.build_dashboard import read_style_extract, style_codes
        heads = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle", "Style Colour", "Style Colour description", "SKU",
                 "SKU description", "Product Type", "Primary Colour", "Supplier Colour"]
        rows = [[1000, "B", "S", "No Clearance Cycle", "100 Red", "Dress", None, None, "Dress", "Red", "Red"],
                [1500, "C", "S", "No Clearance Cycle", None, None, 4400123, "Lipstick", "Lips", "Red", "Red"]]
        wb = io.BytesIO(); pd.DataFrame(rows, columns=heads).to_excel(wb, engine="openpyxl", index=False); wb.seek(0)
        sty = read_style_extract(wb)
        self.assertEqual(style_codes(sty["Style"]).tolist(), ["100 Red", "4400123"])  # the codes the build keys on
        self.assertEqual(sty["Style DESC"].tolist(), ["Dress", "Lipstick"])
        self.assertEqual(sty.attrs["key_label"], "Style colour")

    def test_asr_joins_sku_to_style_colour(self):
        from mfp import read_asr, ASR_COLS
        heads = ["Style Colour", "SKU", "Location", "Quintile", "Class Group"] + [c for _, c in ASR_COLS]
        rows = [["100 Red", None, 1, "A", 1000] + [1] * len(ASR_COLS), [None, 4400123, 1, "A", 1500] + [1] * len(ASR_COLS)]
        wb = io.BytesIO(); pd.DataFrame(rows, columns=heads).to_excel(wb, engine="openpyxl", index=False); wb.seek(0)
        _, asr, _ = read_asr(wb, [{"id": 1000, "desc": "Dresses", "tpc": "B20 Apparel"}, {"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"}])
        self.assertEqual(sorted(map(str, asr["styles"]["code"])), ["100 Red", "4400123"])

    def test_asr_style_colour_and_sku_no_location(self):
        """The style OOS file with Location removed and Style Colour and Sku added (Sku first): rows key on Style Colour,
        summed over their SKUs; a row with no Style Colour keys on its SKU; everything sits on one national row."""
        from mfp import read_asr, ASR_COLS
        heads = ["Sku", "Style Colour", "Quintile", "Class Group"] + [c for _, c in ASR_COLS]
        rows = [[5501, "100 Red", "A", 1000] + [1] * len(ASR_COLS), [5502, "100 Red", "A", 1000] + [1] * len(ASR_COLS),
                [4400123, None, "B", 1500] + [1] * len(ASR_COLS)]
        wb = io.BytesIO(); pd.DataFrame(rows, columns=heads).to_excel(wb, engine="openpyxl", index=False); wb.seek(0)
        _, asr, _ = read_asr(wb, [{"id": 1000, "desc": "Dresses", "tpc": "B20 Apparel"}, {"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"}])
        self.assertEqual(sorted(map(str, asr["styles"]["code"])), ["100 Red", "4400123"])
        self.assertFalse(asr["hasLoc"])
        red = list(map(str, asr["styles"]["code"])).index("100 Red")
        self.assertEqual(sum(v for s, v in zip(asr["sq"]["s"], asr["sq"]["skuloc"]) if s == red), 2)

    def test_asr_cosmetics_homewares_entertainment_by_sku(self):
        """Cosmetics, Homewares and Entertainment always key on the SKU, even with a Style Colour filled in; apparel keeps
        its Style Colour."""
        from mfp import read_asr, ASR_COLS
        heads = ["Style Colour", "Sku", "Quintile", "Class Group"] + [c for _, c in ASR_COLS]
        rows = [["100 Red", 5501, "A", 1000], ["200 Pink", 4400123, "A", 1500], ["200 Pink", 4400124, "A", 1500],
                ["300 Grey", 7700001, "B", 1600], ["400 Blue", 8800001, "B", 1700], ["500 Gold", None, "C", 1500]]
        rows = [r + [1] * len(ASR_COLS) for r in rows]
        wb = io.BytesIO(); pd.DataFrame(rows, columns=heads).to_excel(wb, engine="openpyxl", index=False); wb.seek(0)
        cgs = [{"id": 1000, "desc": "Dresses", "tpc": "B20 Apparel"}, {"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"},
               {"id": 1600, "desc": "Bedding", "tpc": "B50 Homewares"}, {"id": 1700, "desc": "Games", "tpc": "Entertainment"}]
        _, asr, _ = read_asr(wb, cgs)
        self.assertEqual(sorted(map(str, asr["styles"]["code"])), ["100 Red", "4400123", "4400124", "500 Gold", "7700001", "8800001"])

    def test_asr_sku_list_detail(self):
        """ASR Sku list detail: one row per SKU, a DESC column beside each code. Apparel keys on Style Colour and sums its
        SKUs; Cosmetics, Homewares and Entertainment key on the SKU, by the file's own TPC when the index lacks the class
        group. Names come through, and every total is the file's."""
        from mfp import read_asr
        from style_colour_fixtures import SKU_LIST_HEAD
        m = [100.5, 10, 1, 2, 0, 50, 500, 20, 26.5, 4, 1, 1.3]
        rows = [["100 Red", 5501, "Nancy:Red:12", "A", 30, "CW", 1, "Bras", 1000, "DRESSES", 6001, "SUP ONE"] + m,
                ["100 Red", 5502, "Nancy:Red:14", "B", 30, "CW", 1, "Bras", 1000, "DRESSES", 6001, "SUP ONE"] + m,
                ["200 Pink", 4400123, "Lipstick Pink", None, 15, "CM Cosmetics", 2, "Lips", 1500, "LIPS", 6002, "SUP TWO"] + m,
                ["300", 7700001, "Pillow", "A", 50, "HO Home", 3, "Bed", 1600, "BED", 6003, "SUP THREE"] + m]
        wb = io.BytesIO(); pd.DataFrame(rows, columns=SKU_LIST_HEAD).to_excel(wb, engine="openpyxl", index=False); wb.seek(0)
        _, asr, out = read_asr(wb, [{"id": 1000, "desc": "Dresses", "tpc": "B30 Apparel"}, {"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"}])
        self.assertEqual(asr["styles"]["code"], ["100 Red", "4400123", "7700001"])
        self.assertEqual(asr["styles"]["desc"], ["", "Lipstick Pink", "Pillow"])  # a style colour's name isn't one size's
        self.assertEqual(out["alt"].iloc[0], "Nancy")
        self.assertEqual(out["sup"].tolist(), ["SUP ONE", "SUP ONE", "SUP TWO", "SUP THREE"])
        self.assertEqual(asr["q"], ["A", "B", "No quintile"])
        self.assertTrue(asr["bySku"]); self.assertFalse(asr["hasLoc"])
        for k, want in (("sohu", 40), ("s13", 80), ("f13", 106), ("skuloc", 16), ("oos", 4), ("sohr", 402)):
            self.assertAlmostEqual(sum(asr["sq"][k]), want)

    def test_weeks_ranged_is_checked_after_replenishment_ind(self):
        from dashboard.build_dashboard import upload_rules
        for alt in upload_rules()["style"]["alt"]:
            wr = next(o for o in alt["opt"] if "# Weeks Ranged" in o[0].split("|"))
            self.assertEqual(wr[1], "Replenishment Ind|Replenishment Ind ID")


class SplitSkuStyleColourTest(unittest.TestCase):
    """A report uploaded in two files, one headed SKU and the other Style Colour, joins into one table."""

    def _write(self, d, name, heads, rows):
        import pathlib
        p = pathlib.Path(d) / name
        pd.DataFrame(rows, columns=heads).to_excel(p, engine="openpyxl", index=False)
        return str(p)

    def test_style_data_parts(self):
        import tempfile
        from dashboard.build_dashboard import read_style_extract, style_codes
        base = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle"]
        tail = ["Product Type", "Primary Colour", "Supplier Colour"]
        with tempfile.TemporaryDirectory() as d:
            a = self._write(d, "a.xlsx", base + ["Style Colour", "Style Colour Description"] + tail,
                            [[1000, "B", "S", "No Clearance Cycle", "100 Red", "Dress", "Dress", "Red", "Red"]])
            b = self._write(d, "b.xlsx", base + ["SKU", "SKU Description"] + tail,
                            [[1500, "C", "S", "No Clearance Cycle", 4400123, "Lipstick", "Lips", "Red", "Red"]])
            sty = read_style_extract([a, b])
        self.assertEqual(style_codes(sty["Style"]).tolist(), ["100 Red", "4400123"])
        self.assertEqual(sty["Style DESC"].tolist(), ["Dress", "Lipstick"])

    def test_style_inbound_reads_sit_plus_soa_and_soo(self):
        from build_dashboard import style_inbound
        # one "SIT Un + SOA Un" column, as the export has it
        got = style_inbound(pd.DataFrame({"SIT Un + SOA Un": [3, "1,200"], "SOO Un ": [5, None]}))
        self.assertEqual(sorted(got), ["sia", "soo"])
        self.assertEqual(got["sia"].tolist(), [3, 1200])
        self.assertEqual(got["soo"].tolist(), [5, 0])
        # SIT Un and SOA Un as their own columns: added up
        got = style_inbound(pd.DataFrame({"SIT Un": [1, 2], "SOA Un": [10, 20]}))
        self.assertEqual(got["sia"].tolist(), [11, 22])
        self.assertEqual(got["sit"].tolist(), [1, 2])
        # neither: nothing, so the page falls back to the OOS style file
        self.assertEqual(style_inbound(pd.DataFrame({"Sales Un": [1]})), {})

    def test_asr_parts(self):
        import tempfile
        from mfp import read_asr, ASR_COLS
        tail = ["Location", "Quintile", "Class Group"] + [c for _, c in ASR_COLS]
        with tempfile.TemporaryDirectory() as d:
            a = self._write(d, "a.xlsx", ["Style Colour"] + tail, [["100 Red", 1, "A", 1000] + [1] * len(ASR_COLS)])
            b = self._write(d, "b.xlsx", ["SKU"] + tail, [[4400123, 1, "A", 1500] + [1] * len(ASR_COLS)])
            _, asr, _ = read_asr([a, b], [{"id": 1000, "desc": "Dresses", "tpc": "B20 Apparel"}, {"id": 1500, "desc": "Lips", "tpc": "B15 Cosmetics"}])
        self.assertEqual(sorted(map(str, asr["styles"]["code"])), ["100 Red", "4400123"])
