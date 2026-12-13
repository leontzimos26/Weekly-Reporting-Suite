"""Promotional activity sheet -> compact JSON for the Promotions page.

Keeps the offers of every TPC with a GM Department (Cosmetics B15; Apparel B20, B25, B30, B40, B45; Hardgoods
B50, B55; Marketplace & Services B75, B76, B77, B78), the apparel concession businesses under B70 (mapped to their
apparel TPC) and cross-company offers. The page only shows TPCs that the Class Group Index holds.
The latest season in the file is this year (TY); LY is the same half (Summer / Winter) of the financial year
before. Every season of this financial year and last is kept, so the marketing calendar can show either half.
"""
import datetime as dt
import re

import numpy as np
import pandas as pd

try:
    from books import read_excel
except ImportError:  # imported as dashboard.<module> (tests)
    from dashboard.books import read_excel

from build_dashboard import GM_DEPARTMENTS

TPCS = set(GM_DEPARTMENTS)  # every TPC with a GM Department
# B70 concession businesses that belong to an apparel TPC
CONC = [("intimate", "B25"), ("children", "B30"), ("men's footwear", "B20"), ("women's footwear", "B20"),
        ("accessori", "B20"), ("women's", "B45"), ("men's", "B40"), ("apparel", "B45")]  # women's before men's: "women's" contains "men's"
DEPTH = re.compile(r"(\d{1,2})\s*%\s*off|save\s*(\d{1,2})\s*%|(\d{1,2})\s*%", re.I)


def _tpc(tpc_name, business, tpcs=TPCS):
    m = re.match(r"\s*([A-Z]\d{2,3})\b", str(tpc_name))
    code = m.group(1) if m else str(tpc_name)[:3]
    if code in tpcs:
        return code
    if str(tpc_name).startswith("Cross Company"):
        return "XC"
    if code == "B70":
        b = str(business).lower()
        for k, c in CONC:
            if k in b:
                return c
    return None


def _depth(name):
    m = DEPTH.search(str(name))
    if not m:
        return None
    v = next(g for g in m.groups() if g)
    v = int(v)
    return v if 5 <= v <= 90 else None


SEASON_CODE = re.compile(r"^([SW])H\s*(\d{2})$", re.I)


def season_info(code, start_day):
    """(half, financial year) of a season: from its code (SH27 = Summer FY27, WH26 = Winter FY26), else from its dates
    (a season starting in July / August is Summer of the financial year ending the July after)."""
    m = SEASON_CODE.match(str(code).strip())
    if m:
        return ("Summer" if m.group(1).upper() == "S" else "Winter", 2000 + int(m.group(2)))
    mid = pd.Timestamp("1970-01-01") + pd.Timedelta(days=start_day + 91)
    summer = mid.month >= 8 or mid.month == 1
    return ("Summer" if summer else "Winter", mid.year + 1 if summer and mid.month >= 8 else mid.year)


def _dates(s):
    """A date column: real Excel dates as they are; text day-first (31/07/2026, as Australian exports write it),
    except ISO text (2026-07-31). Unreadable -> NaT."""
    def one(v):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return pd.NaT
        if isinstance(v, (pd.Timestamp, dt.datetime, dt.date)):
            return pd.Timestamp(v)
        t = str(v).strip()
        if not t:
            return pd.NaT
        iso = re.match(r"^\d{4}-\d{1,2}-\d{1,2}", t)
        return pd.to_datetime(t, errors="coerce", dayfirst=not iso, yearfirst=bool(iso))
    return pd.to_datetime(s.map(one), errors="coerce").dt.normalize()


def read_promo(path, tpcs=None, half=None, fy=None, today=None):
    """tpcs: the TPC codes to keep (the Class Group Index's; default every TPC with a GM Department). half / fy: the
    season being reported (Summer / Winter, financial year), and today: the build date. TY is that season when the
    file has it, else the latest season of that half that has started by today, so offers already loaded for a
    later season don't take over as this year. Without them TY is the latest season in the file."""
    d = read_excel(path)
    d.columns = [str(c).strip() for c in d.columns]
    need = ["Season", "Week", "Campaign", "OFFER name", "tpc_name", "business_name", "start_date", "end_date", "Offer status",
            "online", "store_availability"]
    miss = [c for c in need if c not in d.columns]
    if miss:
        raise SystemExit(f"Promo: missing column{'s' if len(miss) > 1 else ''} {', '.join(miss)}.")
    keep_tpcs = TPCS | set(tpcs or ())
    d["code"] = [_tpc(t, b, keep_tpcs) for t, b in zip(d["tpc_name"], d["business_name"])]
    d = d[d["code"].notna()].copy()
    # business names drift between seasons ("Accessorie" / "Accessories", "Childrens's" / "Children's", double spaces)
    def canon(s):
        s = re.sub(r"\s+", " ", str(s).strip())
        s = re.sub(r"(?i)\baccessorie\b", "Accessories", s)
        s = re.sub(r"(?i)childrens's", "Children's", s)
        return s
    d["business_name"] = d["business_name"].map(canon)
    d["Season"] = d["Season"].fillna("").astype(str).str.strip()
    # blank or unreadable weeks and dates don't stop the build: offers with no end date are ignored (and counted),
    # as are ones with no week number; a missing start date is the end date (a one-day offer)
    d["wk"] = pd.to_numeric(d["Week"].astype(str).str.extract(r"(\d+)")[0], errors="coerce")
    d["start_date"] = _dates(d["start_date"])
    d["end_date"] = _dates(d["end_date"])
    d["start_date"] = d["start_date"].fillna(d["end_date"])
    bad = d["wk"].isna() | d["end_date"].isna() | (d["Season"] == "")
    if bad.any():
        print(f"WARNING: promo: {int(bad.sum()):,} offers ignored (no end date, week number or season)")
    if bad.all():
        raise SystemExit("Promo: no offer has a readable season, week and end date. Check the export.")
    d = d[~bad].copy()
    d["wk"] = d["wk"].astype(int)
    epoch = pd.Timestamp("1970-01-01")
    day = lambda s: ((s - epoch).dt.days).astype(int)
    # season start = Sunday on or before the earliest week-1 start date
    s0 = {}
    for s in d["Season"].unique():
        w1 = d[(d["Season"] == s) & (d["wk"] == 1)]["start_date"].min()
        if pd.isna(w1):
            w1 = d[d["Season"] == s]["start_date"].min()
        w1 = w1 - pd.Timedelta(days=(w1.weekday() + 1) % 7)
        s0[s] = int((w1 - epoch).days)
    # each season is a half of a financial year: Summer (late July to January) or Winter (February to July)
    info = {s: season_info(s, s0[s]) for s in s0}
    order = sorted(s0, key=lambda s: (info[s][1], info[s][0] == "Winter", s0[s]))
    # TY = the latest season; LY = the same half of the financial year before (SH27 vs SH26), for the Promotions page.
    # The marketing calendar can show either half of this financial year against the same half last financial year.
    ty = order[-1]
    if half or today:
        day0 = (pd.Timestamp(today) - epoch).days if today else None
        exact = [s for s in order if half and fy and info[s] == (half, fy)]
        started = [s for s in order if (not half or info[s][0] == half) and (day0 is None or s0[s] <= day0 + 14)]
        ty = (exact or started or order)[-1]
    ty_half, ty_fy = info[ty]
    ly = next((s for s in reversed(order) if info[s] == (ty_half, ty_fy - 1)), None)
    keep = [s for s in order if info[s][1] in (ty_fy, ty_fy - 1)]
    d = d[d["Season"].isin(keep)]
    cat = lambda col: sorted(d[col].fillna("").astype(str).str.strip().unique())
    camps, buses, stats, avails = cat("Campaign"), cat("business_name"), cat("Offer status"), cat("store_availability")
    ix = lambda vals, col: d[col].fillna("").astype(str).str.strip().map({v: i for i, v in enumerate(vals)}).astype(int).tolist()
    # event description ("SH27 Wk18 MON - Black Friday - Duration Offers"): one calendar event each; its name is the
    # part after the season / week / day and the campaign ("Duration Offers"), the campaign being the overall reference
    if "Event Description" in d.columns:
        evd = d["Event Description"].fillna("").astype(str).map(lambda v: re.sub(r"\s+", " ", v).strip())
    else:
        evd = d["Campaign"].fillna("").astype(str).str.strip()
    evs = sorted(evd.unique())
    def ev_name(desc, camp):
        parts = [p.strip() for p in desc.split(" - ")]
        if parts and re.match(r"(?i)^[SW]H\d+\s+Wk\s*\d+", parts[0]):
            parts = parts[1:]
        if parts and parts[0].lower() == str(camp).strip().lower():
            parts = parts[1:]
        return " - ".join(p for p in parts if p) or str(camp).strip()
    camp_of = dict(zip(evd, d["Campaign"].fillna("").astype(str)))
    ev_names = [ev_name(v, camp_of.get(v, "")) for v in evs]
    ev_ix = {v: i for i, v in enumerate(evs)}
    mix = pd.to_numeric(d.get("perc_est_sales_mix_offer_to_event"), errors="coerce").fillna(0)
    out = {
        "ty": ty, "ly": ly, "s0": [s0.get(ly), s0[ty]], "fy": ty_fy,
        "seasons": [{"code": s, "half": info[s][0], "fy": info[s][1], "s0": s0[s]} for s in keep],
        "camps": camps, "evs": ev_names, "bus": buses, "stats": stats, "avails": avails,
        "rows": {
            "s": np.select([d["Season"] == ty, d["Season"] == (ly or "\0")], [1, 0], -1).tolist(),  # 1 = TY, 0 = LY, -1 = another season
            "sx": d["Season"].map({s: i for i, s in enumerate(keep)}).astype(int).tolist(),  # index into seasons
            "wk": d["wk"].tolist(),
            "tpc": d["code"].tolist(),
            "bus": ix(buses, "business_name"),
            "camp": ix(camps, "Campaign"),
            "ev": evd.map(ev_ix).astype(int).tolist(),
            "st": ix(stats, "Offer status"),
            "av": ix(avails, "store_availability"),
            "on": (d["online"].astype(str).str.upper() == "Y").astype(int).tolist(),
            "a": day(d["start_date"]).tolist(),
            "b": day(d["end_date"]).tolist(),
            "dep": [(-1 if v is None else v) for v in map(_depth, d["OFFER name"])],
            "mix": mix.round(4).tolist(),
            # Brands We Love offers run inside MSS / Stocktake: flagged from the event description so the calendar can colour them
            "bwl": (d["Event Description"].fillna("").astype(str).str.contains("brands we love", case=False).astype(int).tolist()
                    if "Event Description" in d.columns else [0] * len(d)),
            "name": d["OFFER name"].fillna("").astype(str).str.strip().str.slice(0, 220).tolist(),
        },
    }
    return out, len(d)
