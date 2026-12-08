"""Customer Spend Report -> compact JSON for the Consumer Spend page.

One row per day x class group (x brand, when the report has a Brand column): Customer Spend $, B&M and Online Spend. The day (first column) is what places
each row; the season / year labels are not used to decide which year is current. The latest date in the file
is the as-at day, its season starts (week - 1) weeks before the Sunday of its week (the Week column of that
latest row), and LY for any day is the same retail week and weekday of the season before.
"""
import re

import numpy as np
import pandas as pd

from mfp import unmapped

COLS = {"day": "Day", "cg": "Class Group", "desc": "Class Group Name", "half": "Half Year", "week": "Week",
        "cs": "Customer Spend $", "bm": "B&M", "on": "Online Spend"}
# optional: the brand (by name) for the Merchandise view's brand level; the first heading found is used
BRAND_COLS = ("Brand", "Brand Name", "Brand DESC", "Brand Desc", "Brand Description")


def _days(s):
    """Day column -> days since 1970-01-01. Text is day-first (dd/mm/yyyy); Excel dates come through as dates."""
    d = pd.to_datetime(s, dayfirst=True, errors="coerce", format="mixed")
    return ((d.dt.normalize() - pd.Timestamp("1970-01-01")).dt.days)


def read_cs(path, cgs):
    d = pd.read_excel(path, engine="calamine")
    d.columns = [str(c).strip() for c in d.columns]
    miss = [v for v in COLS.values() if v not in d.columns and v != COLS["half"]]
    if miss:
        raise SystemExit(f"Customer Spend Report: missing columns {', '.join(miss)}")
    d["_d"] = _days(d[COLS["day"]])
    d["_c"] = pd.to_numeric(d[COLS["cg"]], errors="coerce")
    d = d[d["_d"].notna() & d["_c"].notna()].copy()
    d["_d"] = d["_d"].astype(int); d["_c"] = d["_c"].astype(int)
    for k in ("cs", "bm", "on"):
        d[k] = pd.to_numeric(d[COLS[k]], errors="coerce").fillna(0.0)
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
    g = d.groupby(keys)[["cs", "bm", "on"]].sum().reset_index()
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
           **{k: np.round(g[k].to_numpy()).astype(int).tolist() for k in ("cs", "bm", "on")}}
    if bn:  # brand index per row (-1 = no brand given) and the brand names
        out["b"] = g["_b"].tolist(); out["bn"] = bn
    return cgs, out, len(d)
