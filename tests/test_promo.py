"""Promo sheet reader: seasons as halves of the financial year, TY / LY pairing and which seasons are kept."""
import datetime as dt
import pathlib
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "dashboard"))
from promo import read_promo, season_info  # noqa: E402

COLS = ["Season", "Week", "Campaign", "Event Description", "OFFER name", "tpc_name", "business_name", "start_date", "end_date",
        "Offer status", "online", "store_availability", "perc_est_sales_mix_offer_to_event"]


def sheet(seasons):
    rows = []
    for code, start in seasons:
        for w in (1, 2):
            a = pd.Timestamp(start) + pd.Timedelta(days=7 * (w - 1) + 1)
            rows.append([code, f"Wk{w:02d}", "Brand Event", f"{code} Wk{w:02d} MON - Brand Event - Duration Offers", "30% off selected styles",
                         "B40 - Menswear", "Mens Business", a, a + pd.Timedelta(days=3), "Closed", "Y", "All Stores", 0.1])
    return pd.DataFrame(rows, columns=COLS)


def read(seasons):
    with tempfile.TemporaryDirectory() as t:
        p = pathlib.Path(t) / "Promo.xlsx"
        sheet(seasons).to_excel(p, index=False)
        return read_promo(p)[0]


class SeasonInfo(unittest.TestCase):
    def test_codes(self):
        self.assertEqual(season_info("SH27", 0), ("Summer", 2027))
        self.assertEqual(season_info("wh26", 0), ("Winter", 2026))

    def test_dates_when_the_code_is_not_a_half(self):
        day = lambda d: (pd.Timestamp(d) - pd.Timestamp("1970-01-01")).days
        self.assertEqual(season_info("Summer 27", day("2026-07-26")), ("Summer", 2027))
        self.assertEqual(season_info("Winter 26", day("2026-01-25")), ("Winter", 2026))


class Pairing(unittest.TestCase):
    def test_ly_is_the_same_half_last_financial_year(self):
        # WH26 sorts after SH27 by name and sits between SH26 and SH27 by date: LY for SH27 is still SH26
        pr = read([("SH26", dt.date(2025, 7, 27)), ("WH26", dt.date(2026, 1, 25)), ("SH27", dt.date(2026, 7, 26))])
        self.assertEqual((pr["ty"], pr["ly"], pr["fy"]), ("SH27", "SH26", 2027))
        self.assertEqual([(x["code"], x["half"], x["fy"]) for x in pr["seasons"]],
                         [("SH26", "Summer", 2026), ("WH26", "Winter", 2026), ("SH27", "Summer", 2027)])
        r = pr["rows"]
        self.assertEqual([pr["seasons"][i]["code"] for i in r["sx"]], ["SH26"] * 2 + ["WH26"] * 2 + ["SH27"] * 2)
        self.assertEqual(r["s"], [0, 0, -1, -1, 1, 1])  # Promotions compares TY with LY only

    def test_older_financial_years_are_dropped(self):
        pr = read([("WH25", dt.date(2025, 1, 26)), ("SH26", dt.date(2025, 7, 27)), ("SH27", dt.date(2026, 7, 26))])
        self.assertEqual([x["code"] for x in pr["seasons"]], ["SH26", "SH27"])
        self.assertEqual(len(pr["rows"]["s"]), 4)

    def test_latest_season_winter(self):
        pr = read([("SH27", dt.date(2026, 7, 26)), ("WH26", dt.date(2026, 1, 25)), ("WH27", dt.date(2027, 1, 24))])
        self.assertEqual((pr["ty"], pr["ly"]), ("WH27", "WH26"))


class MissingDates(unittest.TestCase):
    def test_blank_or_unreadable_dates_dont_stop_the_build(self):
        d = sheet([("SH27", dt.date(2026, 7, 26))])
        extra = d.iloc[[0, 0, 0, 0]].copy()
        extra["start_date"] = [d["start_date"][0], None, None, d["start_date"][0]]
        extra["end_date"] = [None, d["end_date"][0], "TBC", d["end_date"][0]]
        extra["Week"] = ["Wk01", "Wk01", "Wk01", "TBC"]
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / "Promo.xlsx"
            pd.concat([d, extra]).to_excel(p, index=False)
            pr, n = read_promo(p)
        r = pr["rows"]
        # kept: the 2 complete offers and the one with no start date (a one-day offer);
        # ignored: no end date (blank or unreadable), and no week number
        self.assertEqual(len(r["a"]), 3)
        self.assertEqual(r["a"][2], r["b"][2])


if __name__ == "__main__":
    unittest.main()
