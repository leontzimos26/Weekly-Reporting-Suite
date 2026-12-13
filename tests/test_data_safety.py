"""Broken or unusual uploads either build the right numbers or stop with a clear message: never silently wrong."""
import datetime as dt
import pathlib
import sys
import tempfile
import unittest

import numpy as np
import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "dashboard"))
from build_dashboard import FACT_METRICS, class_index, clean_location, store_index, to_int32  # noqa: E402
from mfp import build_mfp, read_asr, read_upload, MEASURES  # noqa: E402
from promo import read_promo  # noqa: E402

MCOLS = [c for _, c, _ in FACT_METRICS]


class Tmp(unittest.TestCase):
    def setUp(self):
        self._t = tempfile.TemporaryDirectory()
        self.dir = pathlib.Path(self._t.name)

    def tearDown(self):
        self._t.cleanup()

    def xlsx(self, df, name, **kw):
        p = self.dir / name
        df.to_excel(p, index=False, **kw)
        return p


class Measures(unittest.TestCase):
    def test_blank_cells_are_zero_not_minus_21_million(self):
        self.assertEqual(to_int32(pd.Series([np.nan, 5.0, "1,200", "n/a"], name="Sales $"), True).tolist(), [0, 500, 120000, 0])


def loc_frame(**over):
    row = {"Location ID": 1, "Class Group ID": 1000, "Brand ID": "Alpha", "Product Type ID": "Tops", "Clearance Cycle": "No Clearance Cycle",
           **{c: 1.0 for c in MCOLS}}
    row.update(over)
    return pd.DataFrame([row, {**row, "Location ID": 2}])


class Location(unittest.TestCase):
    def test_headings_match_whatever_the_capitals_and_spaces(self):
        d = loc_frame().rename(columns={"Class Group ID": "Class group ID", "Sales $": "Sales $ "})
        out = clean_location(d, MCOLS)
        self.assertIn("Class Group ID", out.columns)
        self.assertEqual(out["Sales $"].tolist(), [1.0, 1.0])

    def test_row_with_figures_but_no_ids_stops_the_build(self):
        d = loc_frame()
        d.loc[0, "Class Group ID"] = None
        with self.assertRaises(SystemExit) as e:
            clean_location(d, MCOLS)
        self.assertIn("blank or non-numeric", str(e.exception))

    def test_empty_row_with_no_ids_is_dropped(self):
        d = loc_frame()
        d.loc[0, "Location ID"] = None
        for c in MCOLS:
            d.loc[0, c] = None
        self.assertEqual(len(clean_location(d, MCOLS)), 1)


class Indexes(unittest.TestCase):
    def test_class_index_read_by_heading_when_columns_move(self):
        heads = ["Class Group ID", "Class Group DESC", "Planning TPC ID", "Planning TPC DESC", "Planning Category ID", "Planning Category DESC",
                 "Planning Major Category ID", "Planning Major Category DESC", "Merchandise Mix ID"]
        d = pd.DataFrame([[1000, "TEES", "B40", "Menswear", "C1", "Tops", "M1", "Mens tops", "MEBs"]], columns=heads)
        moved = d[[heads[1], heads[0]] + heads[2:]]
        self.assertTrue(class_index(moved).equals(class_index(d)))
        self.assertEqual(class_index(moved).loc[1000, "desc"], "TEES")

    def test_store_index_read_by_heading_with_an_extra_column(self):
        d = pd.DataFrame([[1, "Store 01", "BNM STORES", 20, "NSW", "Premium", None, "2026 Closure"]],
                         columns=["Location ID", "Location name", "Store type", "Region ID", "Region", "Store cluster", "Fulfilment type", "David Jones index"])
        extra = d.assign(State="NSW")[["Location ID", "State"] + list(d.columns[1:])]
        self.assertEqual(store_index(extra).iloc[0].tolist(), store_index(d).iloc[0].tolist())
        self.assertEqual(store_index(extra).iloc[0]["type"], "BNM STORES")

    def test_old_ten_column_store_index(self):
        d = pd.DataFrame([[1, "Store 01", "BNM STORES", 20, "NSW", "Premium", 1, "Store 01", None, "DJs Store"]],
                         columns=["Location", "Location Name", "Store Type", "Region", "Region Name", "Store Cluster", "Location.1", "Location Name.1",
                                  "Fulfilemnt Type", "David Jones Index"])
        r = store_index(d).iloc[0]
        self.assertEqual((r["region_id"], r["region"], r["dj"]), (20, "NSW", "DJs Store"))


class Asr(Tmp):
    def test_ly_column_never_stands_in_for_this_year(self):
        cols = ["Style", "Location", "Quintile", "Class Group", "SOH $", "SOH Un", "SIT Un", "SOA Un", "SOO Un", "Sales Gross Un Last 13 Wks",
                "Repl Fcst Un (Next 13 Wk)", "Sku/Loc Count", "OOS Count LY", "OOS Count"]
        d = pd.DataFrame([[100, 1, "A", 1000, 10, 1, 0, 0, 0, 5, 5, 4, 0, 3]], columns=cols)
        _, asr, _ = read_asr(self.xlsx(d, "ASR.xlsx"), [])
        self.assertEqual(asr["sq"]["oos"], [3])


def calendar(path, codes):
    rows = [["Australia", None, None, None, None], ["Week", "Season", "Quarter", "Month", "Week"]]
    rows += [[c, "Summer", "Q1", "Aug", i + 1] for i, c in enumerate(codes)]
    pd.DataFrame(rows).to_excel(path, index=False, header=False, sheet_name="Sheet1")
    return path


def mfp_frame(weeks, rc=("Regular", "Clearance")):
    rows = [{"Week": w, "Class Group ID": 1000, "Regular or clearance": r, **{c: 10 for _, c, _ in MEASURES}} for w in weeks for r in rc]
    return pd.DataFrame(rows)


class Mfp(Tmp):
    def test_blank_class_group_is_not_filled_from_the_row_above(self):
        d = mfp_frame(["SH27 Wk01"])
        d["Class Group ID"] = d["Class Group ID"].astype(object)
        d.loc[1, "Class Group ID"] = None
        u = read_upload(self.xlsx(d, "MFP.xlsx"))
        self.assertEqual(len(u), 1)

    def test_clearance_short_forms_and_unknown_labels(self):
        u = read_upload(self.xlsx(mfp_frame(["SH27 Wk01"], rc=("REGULAR", "CLR")), "MFP.xlsx"))
        self.assertEqual(sorted(u["rc"]), ["Clearance", "Regular"])
        with self.assertRaises(SystemExit):
            read_upload(self.xlsx(mfp_frame(["SH27 Wk01"], rc=("Regular", "Markdown")), "MFP2.xlsx"))

    def test_weeks_missing_from_the_calendar_stop_the_build(self):
        cal = calendar(self.dir / "Index MFP.xlsx", ["SH27 Wk01", "SH27 Wk02"])
        cgs = [{"id": 1000, "desc": "X", "gmd": "Apparel", "tpc": "B40 Menswear", "mcat": "m", "cat": "c", "mix": "MEBs", "remit": "R"}]
        _, meta, *_ = build_mfp(self.xlsx(mfp_frame(["SH27 Wk01", "SH28 Wk01"]), "MFP.xlsx"), cal, [dict(c) for c in cgs], "SH27 Wk01")
        self.assertEqual(meta["n"], 2)  # SH27 Wk01 kept (regular and clearance); SH28 skipped with a warning
        with self.assertRaises(SystemExit):
            build_mfp(self.xlsx(mfp_frame(["SH28 Wk01"]), "MFP2.xlsx"), cal, [dict(c) for c in cgs], "SH27 Wk01")


PROMO_COLS = ["Season", "Week", "Campaign", "Event Description", "OFFER name", "tpc_name", "business_name", "start_date", "end_date",
              "Offer status", "online", "store_availability", "perc_est_sales_mix_offer_to_event"]


def promo_row(season, start, tpc="B40 - Menswear", end=None):
    return [season, "Wk01", "Event", f"{season} Wk01 MON - Event - Offers", "30% off", tpc, "Mens Business", start,
            end if end is not None else start, "Closed", "Y", "All Stores", 0.1]


class Promo(Tmp):
    def read(self, rows, **kw):
        return read_promo(self.xlsx(pd.DataFrame(rows, columns=PROMO_COLS), "Promo.xlsx"), **kw)[0]

    def test_text_dates_are_day_first(self):
        pr = self.read([promo_row("SH27", "03/08/2026", end="05/08/2026"), promo_row("SH27", "2026-08-03", end="2026-08-05")])
        day = (pd.Timestamp("2026-08-03") - pd.Timestamp("1970-01-01")).days
        self.assertEqual(pr["rows"]["a"], [day, day])

    def test_offers_loaded_for_a_later_season_dont_take_over_as_this_year(self):
        rows = [promo_row("SH26", pd.Timestamp("2025-07-29")), promo_row("SH27", pd.Timestamp("2026-07-28")), promo_row("SH28", pd.Timestamp("2027-07-27"))]
        pr = self.read(rows, half="Summer", today=dt.date(2026, 12, 13))
        self.assertEqual((pr["ty"], pr["ly"]), ("SH27", "SH26"))
        self.assertEqual(self.read(rows, half="Summer", fy=2027, today=dt.date(2027, 8, 10))["ty"], "SH27")
        self.assertEqual(self.read(rows)["ty"], "SH28")  # no season given: the latest, as before

    def test_new_tpc_in_the_class_group_index_is_kept(self):
        rows = [promo_row("SH27", pd.Timestamp("2026-07-28")), promo_row("SH27", pd.Timestamp("2026-07-28"), tpc="B60 - Home")]
        self.assertEqual(len(self.read(rows)["rows"]["a"]), 1)
        self.assertEqual(len(self.read(rows, tpcs={"B60"})["rows"]["a"]), 2)

    def test_blank_season_is_ignored(self):
        rows = [promo_row("SH27", pd.Timestamp("2026-07-28")), promo_row(None, pd.Timestamp("2026-07-28"))]
        self.assertEqual(len(self.read(rows)["rows"]["a"]), 1)


if __name__ == "__main__":
    unittest.main()
