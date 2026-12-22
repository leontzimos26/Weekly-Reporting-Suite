"""Customer Spend Report reader: the cube export layout (Consumer Spend for Dashboard) and the original one."""
import pathlib
import sys
import tempfile
import unittest

import pandas as pd

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "dashboard"))
from cs import read_cs  # noqa: E402

DAYS = pd.date_range("2025-07-27", periods=7).append(pd.date_range("2026-07-26", periods=10))


def sheet(cube):
    rows = []
    for d in DAYS:
        season, wk = ("SH26", 1) if d.year == 2025 else ("SH27", (d - DAYS[7]).days // 7 + 1)
        for cg, name, brand, bm, on in ((1115, "PB REGATTA", "Regatta", 100.0, 20.0), (1138, "GUESS", "Guess", 50.0, 5.0), (1138, "GUESS", "Lauren Ralph Lauren", 30.0, 3.0)):
            day = d.strftime("%a %d/%m/%y") if cube else d.strftime("%d/%m/%Y")
            rows.append([day, cg, name, season, f"Wk{wk:02d}", d.strftime("%a"), brand, 0, 0, 0, bm + on, bm, on])
    head = (["Day", "Class Group", "", "Half Year", "Week", "Weekday", "Parent Brand", "Sales $", "1st GP $", "Sales Un", "Customer Spend $", "Customer Spend $ POS", "Customer Spend $ ORDERS"]
            if cube else ["Day", "Class Group", "Class Group Name", "Half Year", "Week", "Weekday", "Parent Brand", "Sales $", "1st GP $", "Sales Un", "Customer Spend $", "B&M", "Online Spend"])
    return pd.DataFrame(rows, columns=head)


class ReadCs(unittest.TestCase):
    def read(self, df):
        with tempfile.TemporaryDirectory() as t:
            p = pathlib.Path(t) / "cs.xlsx"; df.to_excel(p, index=False)
            return read_cs(p, [])

    def test_cube_layout(self):
        cgs, out, n = self.read(sheet(True))
        self.assertEqual(n, len(DAYS) * 3)
        self.assertEqual([c["desc"] for c in cgs], ["PB REGATTA", "GUESS"])
        self.assertEqual(out["last"], (DAYS[-1] - pd.Timestamp("1970-01-01")).days)
        self.assertEqual(out["s0"], (DAYS[7] - pd.Timestamp("1970-01-01")).days)
        self.assertEqual(out["wk"], 2)
        self.assertEqual(out["bn"], ["Guess", "Lauren Ralph Lauren", "Regatta"])
        self.assertEqual(sum(out["bm"]), 180 * len(DAYS)); self.assertEqual(sum(out["on"]), 28 * len(DAYS))

    def test_original_layout(self):
        cgs, out, _ = self.read(sheet(False))
        self.assertEqual([c["desc"] for c in cgs], ["PB REGATTA", "GUESS"])
        self.assertEqual(sum(out["cs"]), 208 * len(DAYS))

    def test_no_brand(self):
        _, out, _ = self.read(sheet(True).drop(columns=["Parent Brand"]))
        self.assertNotIn("bn", out); self.assertNotIn("b", out)

    def test_sales(self):
        df = sheet(True); df["Sales $"] = [100.0, 40.0, None] * len(DAYS)  # a blank counts as 0
        _, out, _ = self.read(df)
        self.assertEqual(len(out["sl"]), len(out["d"]))
        self.assertEqual(sum(out["sl"]), 140 * len(DAYS))
        # no Sales $ column: the measure is left out, everything else reads the same
        _, bare, _ = self.read(df.drop(columns=["Sales $"]))
        self.assertNotIn("sl", bare)
        self.assertEqual(bare, {k: v for k, v in out.items() if k != "sl"})


if __name__ == "__main__":
    unittest.main()
