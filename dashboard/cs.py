"""Customer Spend Report -> compact JSON for the Consumer Spend page.

One row per day x class group (x parent brand, when the report has a Parent Brand column): Customer Spend $, B&M and
Online Spend, plus Sales $ when the report has that column. Two layouts are read: the original (Class Group Name, B&M, Online Spend) and the cube export
"Consumer Spend for Dashboard" (class group name in the unheaded column after Class Group, Day as "Sun 27/07/25",
Customer Spend $ POS = B&M and Customer Spend $ ORDERS = online, Parent Brand after Weekday). The day is what places
each row; the season / year labels are not used to decide which year is current. The latest date in the file
is the as-at day, its season starts (week - 1) weeks before the Sunday of its week (the Week column of that
latest row), and LY for any day is the same retail week and weekday of the season before.
"""
import re

import numpy as np
import pandas as pd

try:
    from books import read_excel
except ImportError:  # imported as dashboard.<module> (tests)
    from dashboard.books import read_excel

from mfp import unmapped

COLS = {"day": "Day", "cg": "Class Group", "desc": "Class Group Name", "half": "Half Year", "week": "Week",
        "cs": "Customer Spend $", "bm": "B&M", "on": "Online Spend"}
# other headings the same measure goes by (the cube export)
ALT = {"bm": ("Customer Spend $ POS",), "on": ("Customer Spend $ ORDERS",)}
# optional: the brand (by name) for the Merchandise view's brand level; the first heading found is used.
# The export carries it as Parent Brand, right after Weekday (read by name, so position doesn't matter); the
# dashboard's Brand is the parent brand
BRAND_COLS = ("Parent Brand", "Brand", "Brand Name", "Brand DESC", "Brand Desc", "Brand Description")

# optional: sales beside the spend, as the dashboard's Sales $ columns; left off when the report has no such heading
SALES_COL = "Sales $"


def _days(s):
    """Day column -> days since 1970-01-01. Text is day-first (dd/mm/yyyy, or "Sun 27/07/25" with the weekday and a
    2-digit year); Excel dates come through as dates."""
    if s.dtype == object or pd.api.types.is_string_dtype(s):
        s = s.astype(str).str.replace(r"^\s*[A-Za-z]{3,9},?\s+", "", regex=True)
    d = pd.to_datetime(s, dayfirst=True, errors="coerce", format="mixed")
    return ((d.dt.normalize() - pd.Timestamp("1970-01-01")).dt.days)


def read_cs(path, cgs):
    d = read_excel(path)
    d.columns = [str(c).strip() for c in d.columns]
    ren = {}
    for k, alts in ALT.items():
        if COLS[k] not in d.columns:
            ren.update({a: COLS[k] for a in alts[:1] if a in d.columns})
    # class group name: its own heading, else the unheaded column right after Class Group
    if COLS["desc"] not in d.columns and COLS["cg"] in d.columns:
        i = list(d.columns).index(COLS["cg"]) + 1
        if i < len(d.columns) and str(d.columns[i]).startswith("Unnamed"):
            ren[d.columns[i]] = COLS["desc"]
    d = d.rename(columns=ren)
    if COLS["desc"] not in d.columns:
        d[COLS["desc"]] = ""
    miss = [v for k, v in COLS.items() if v not in d.columns and k != "half"]
    miss = [m + "".join(f" (or {a})" for k, v in COLS.items() if v == m for a in ALT.get(k, ())) for m in miss]
    if miss:
        raise SystemExit(f"Customer Spend Report: missing columns {', '.join(miss)}")
    d["_d"] = _days(d[COLS["day"]])
    d["_c"] = pd.to_numeric(d[COLS["cg"]], errors="coerce")
    d = d[d["_d"].notna() & d["_c"].notna()].copy()
    d["_d"] = d["_d"].astype(int); d["_c"] = d["_c"].astype(int)
    vals = {k: COLS[k] for k in ("cs", "bm", "on")}
    if SALES_COL in d.columns:
        vals["sl"] = SALES_COL
    for k, c in vals.items():
        d[k] = pd.to_numeric(d[c], errors="coerce").fillna(0.0)
    known = {c["id"]: i for i, c in enumerate(cgs)}
    names = d.groupby("_c")[COLS["desc"]].first()
    for cid, desc in names.items():
        if cid not in known:
            cgs.append({"id": int(cid), "desc": str(desc).strip(), **unmapped("customer spend")}); known[cid] = len(cgs) - 1
    d["_ci"] = d["_c"].map(known).astype(int)
    bcol = next((c for c in BRAND_COLS if c in d.columns), None)
    keys, bn = ["_d", "_ci"], None
    if bcol:
        b = d[bcol].fillna("").astype(str).str.strip()
        bn = sorted(set(b) - {""})
        if bn:
            ix = {n: i for i, n in enumerate(bn)}
            d["_b"] = b.map(lambda n: ix.get(n, -1)).astype(int)
            keys.append("_b")
        else:
            bn = None
    g = d.groupby(keys)[list(vals)].sum().reset_index()
    last = int(d["_d"].max())
    wk = d.loc[d["_d"] == last, COLS["week"]].astype(str).map(lambda s: re.search(r"\d+", s)).dropna()
    wk = int(wk.iloc[0].group()) if len(wk) else 1
    sun = last - ((last + 4) % 7)  # 1970-01-01 was a Thursday: (day + 4) % 7 is 0 on Sundays
    s0 = sun - 7 * (wk - 1)
    # LY is matched on retail week and weekday (Wk13 Monday vs Wk13 Monday LY): LY week 1 starts 52 weeks
    # earlier, or 53 in a 53-week year, whichever Sunday the file labels as week 1
    wn = d.groupby("_d")[COLS["week"]].first().astype(str).str.extract(r"(\d+)")[0].astype(float)
    ly0 = next((x for x in (s0 - 364, s0 - 371) if wn.get(x) == 1), s0 - 364)
    half = ""
    if COLS["half"] in d.columns:
        h = d.loc[d["_d"] == last, COLS["half"]].astype(str).str.strip()
        half = h.iloc[0] if len(h) else ""
    out = {"last": last, "s0": s0, "ly0": ly0, "wk": wk, "half": half,
           "d": g["_d"].tolist(), "c": g["_ci"].tolist(),
           **{k: np.round(g[k].to_numpy()).astype(int).tolist() for k in vals}}
    if bn:  # brand index per row (-1 = no brand given) and the brand names
        out["b"] = g["_b"].tolist(); out["bn"] = bn
    return cgs, out, len(d)
