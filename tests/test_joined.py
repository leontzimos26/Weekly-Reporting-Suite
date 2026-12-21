"""The joined table of a report uploaded in several files, kept for download from the Data refresh page."""
import datetime as dt
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

import openpyxl
import pandas as pd

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "dashboard"))
import books  # noqa: E402
import netlify_build as nb  # noqa: E402

TOP = [["Detail", None, None, None, None], ["Code", "Quintile", "Start", "Sales $", "Live"]]
ROWS = [["00123", "NA", dt.datetime(2026, 8, 3), 10.25, True], ["A & <B>", None, dt.datetime(2026, 8, 4, 13, 30), -3, False],
        [" padded ", "C", None, 0, True], ["00124", "D", dt.datetime(2026, 8, 5), 1e-7, None]]


def book(path, rows, sheet="Export 1"):
    wb = openpyxl.Workbook()
    wb.active.title = sheet
    for r in rows:
        wb.active.append(r)
    wb.save(path)
    return path


class Joined(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.dir = pathlib.Path(t.name)

    def parts(self, stem="Promo"):  # the second repeats the last row of the first
        return [book(self.dir / f"{stem}.xlsx", TOP + ROWS[:2]), book(self.dir / f"{stem} (2).xlsx", TOP + ROWS[1:])]

    def test_headings_once_no_repeats_and_every_cell_as_it_was(self):
        out = self.dir / "out.xlsx"
        self.assertEqual(books.write_joined(self.parts(), out), {"rows": 6, "sheets": 1})
        wb = openpyxl.load_workbook(out)  # a second reader, stricter than the one the build uses
        self.assertEqual(wb.sheetnames, ["Export 1"])
        self.assertEqual([list(r) for r in wb.active.iter_rows(values_only=True)], TOP + ROWS)

    def test_past_the_row_limit_the_rows_carry_on_in_another_sheet(self):
        out = self.dir / "out.xlsx"
        self.assertEqual(books.write_xlsx(pd.DataFrame({0: range(7)}), out, "S", limit=3), 3)
        wb = openpyxl.load_workbook(out)
        self.assertEqual({w.title: [r[0] for r in w.iter_rows(values_only=True)] for w in wb}, {"S": [0, 1, 2], "S (2)": [3, 4, 5], "S (3)": [6]})

    def test_the_build_keeps_split_reports_in_parts_and_never_fails_on_them(self):
        blobs = self.dir / "blobs"
        blobs.mkdir()
        files = {"Promo.xlsx": self.parts(), "Aged Health.xlsx": [self.dir / "Aged Health.xlsx"] * 2, "MFP Upload.xlsx": [book(self.dir / "MFP Upload.xlsx", TOP)]}
        (self.dir / "Aged Health.xlsx").write_text("not a workbook")
        cfg = {"uploads": {"promo": ["a-promo", "b-promo"], "aged": ["a-aged", "b-aged"], "mfp": ["a-mfp"]}}
        with mock.patch.multiple(nb, DATA=self.dir, OUT_BLOBS=blobs, PART=1000):
            t = nb.joined_tables(cfg, files.get)
        self.assertEqual(sorted(t), ["aged", "promo"])  # one file needs no join; an unreadable one only says why
        self.assertIn("Cannot detect file format", t["aged"]["error"])
        self.assertEqual((t["promo"]["v"], t["promo"]["rows"]), (["a-promo", "b-promo"], 6))
        data = b"".join((blobs / f"tbl_promo_{i}").read_bytes() for i in range(t["promo"]["parts"]))
        self.assertEqual(len(data), t["promo"]["size"])
        (self.dir / "again.xlsx").write_bytes(data)
        self.assertEqual(len(pd.read_excel(self.dir / "again.xlsx", header=None)), 6)


if __name__ == "__main__":
    unittest.main()
