"""The class group code is the key: names come from the Class Group Index, and quirks in the index don't break the build."""
import io
import unittest

import pandas as pd

from dashboard.build_dashboard import class_index
from dashboard.mfp import bridge

HEAD = ["Class Group ID", "Class Group DESC", "Planning TPC ID", "Planning TPC DESC", "Planning Category ID",
        "Planning Category DESC", "Major Category ID", "Major Category DESC", "Merchandise Mix", "Remit"]


def row(cid, desc, remit="Remit A"):
    return [cid, desc, "B20", "Footwear", "C1", "Shoes", "M20", "Footwear major", "MEBs", remit]


def read(rows):
    """Through a real workbook, as the build reads it."""
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=HEAD).to_excel(buf, index=False)
    buf.seek(0)
    return class_index(pd.read_excel(buf, engine="calamine"))


class ClassIndexTest(unittest.TestCase):
    def test_keyed_on_code_with_names_from_index(self):
        cgi = read([row(1234, "DRESSES"), row(2345, "KNITWEAR")])
        self.assertEqual(list(cgi.index), [1234, 2345])
        self.assertEqual(cgi.loc[1234, "desc"], "DRESSES")
        self.assertEqual(cgi.loc[2345, "remit"], "Remit A")

    def test_renamed_class_group_keeps_its_code(self):
        before, after = read([row(1234, "DRESSES")]), read([row(1234, "DRESSES & JUMPSUITS")])
        self.assertEqual(list(before.index), list(after.index))
        self.assertEqual(after.loc[1234, "desc"], "DRESSES & JUMPSUITS")

    def test_blank_total_and_text_rows_are_skipped(self):
        cgi = read([row(1234, "DRESSES"), [None] * len(HEAD), ["Total"] + [None] * (len(HEAD) - 1), row("2345", "KNITWEAR")])
        self.assertEqual(list(cgi.index), [1234, 2345])
        self.assertEqual(cgi.index.dtype, "int64")

    def test_duplicate_code_keeps_first_row(self):
        cgi = read([row(1234, "DRESSES"), row(1234, "DRESSES (OLD NAME)", "Remit B")])
        self.assertEqual(len(cgi), 1)
        self.assertEqual(cgi.loc[1234, "desc"], "DRESSES")
        self.assertEqual(cgi.loc[1234, "remit"], "Remit A")

    def test_no_remit_column(self):
        rows = [r[:9] for r in [row(1234, "DRESSES")]]
        buf = io.BytesIO()
        pd.DataFrame(rows, columns=HEAD[:9]).to_excel(buf, index=False)
        buf.seek(0)
        cgi = class_index(pd.read_excel(buf, engine="calamine"))
        self.assertTrue(pd.isna(cgi.loc[1234, "remit"]))


class MfpBridgeOverrideTest(unittest.TestCase):
    def test_blank_override_rows_are_skipped(self):
        from dashboard.mfp import MEASURES
        u = pd.DataFrame({"cgid": [9999], "cgdesc": ["NEW CLASS GROUP"], **{c: [1.0] for _, c, _k in MEASURES}})
        ov = pd.DataFrame({"Class Group ID": [9999, None], "TPC": ["B20 Footwear", None], "Major category": ["M", None],
                           "Category": ["C", None], "Merchandise mix": ["MEBs", None]})
        cgs, table = bridge(u, [], ov)
        self.assertEqual([c["id"] for c in cgs], [9999])
        self.assertEqual(table["Bridged by"].tolist(), ["Override"])


if __name__ == "__main__":
    unittest.main()
