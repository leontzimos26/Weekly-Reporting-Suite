"""MFP (merchandise financial plan) data for the Category report and WSSI pages.

Reads the MFP Upload extract (week x class group x regular/clearance, with
WP/LY/BD/CP measures) and the MFP index (calendar: season, quarter, month, week).
Class groups are bridged to the Class Group Index; ones it doesn't hold get an
inferred hierarchy (nearest class group ID for TPC, name prefix for merch mix)
which an optional override workbook can correct.
"""
import re

import numpy as np
import pandas as pd

# measure key -> (source column, kind); kind "flow" sums over weeks, "stock" is closing
MEASURES = []
for m, label, kind in [("s", "Sls inc Conc R", "flow"), ("gp", "2nd GP inc Conc $", "flow"),
                       ("dl", "Deals in 2nd GP $", "flow"), ("md", "Ttl MD R", "flow"),
                       ("in", "Int C", "flow"), ("st", "CSOH C", "stock")]:
    for v in ["ly", "bd", "cp", "ty"]:
        src = {"ty": "WP", "ly": "LY", "bd": "BD", "cp": "CP"}[v]
        MEASURES.append((f"{m}_{v}", f"BU {src} {label}", kind))


def _num(s):
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False), errors="coerce").fillna(0)


def read_calendar(path):
    cal = pd.read_excel(path, sheet_name="Sheet1", header=None, engine="calamine")
    cal = cal.iloc[2:, :5].dropna(subset=[0])
    cal.columns = ["code", "season", "quarter", "month", "sw"]
    weeks = []
    for r in cal.itertuples():
        m = re.match(r"([A-Z]+)(\d+)\s+Wk(\d+)", str(r.code).strip())
        weeks.append({"code": str(r.code).strip(), "season": str(r.season).strip(), "half": m.group(1) + m.group(2),
                      "fy": "FY" + m.group(2), "quarter": str(r.quarter).strip(), "month": str(r.month).strip(),
                      "wk": int(m.group(3))})
    return weeks


def read_upload(path):
    hdr = pd.read_excel(path, header=None, nrows=2, engine="calamine").iloc[1].tolist()
    u = pd.read_excel(path, header=None, skiprows=2, engine="calamine")
    u.columns = ["wk", "cg", "rc"] + [str(c).strip() for c in hdr[3:]]
    u[["wk", "cg"]] = u[["wk", "cg"]].ffill()
    u["wk"] = u["wk"].astype(str).str.strip()
    u["rc"] = u["rc"].astype(str).str.strip()
    u["cgid"] = u["cg"].astype(str).str.extract(r"^\s*(\d+)")[0].astype(int)
    u["cgdesc"] = u["cg"].astype(str).str.replace(r"^\s*\d+\s*", "", regex=True).str.strip()
    for _, col, _k in MEASURES:
        u[col] = _num(u[col])
    return u


def infer_mix(desc, fallback):
    d = " " + desc.upper() + " "
    if d.startswith(" NB "):
        return "National Brand"
    if d.startswith(" PB "):
        return "MEBs"
    if d.startswith(" NT ") or re.search(r"CNC|CNSM|CONC", d):
        return "Merchandise Concession"
    return fallback


def bridge(u, cgs, overrides=None):
    """Extend cgs (list of dicts from the Class Group Index) with MFP-only class groups.
    Returns (cgs, bridge_table)."""
    known = {c["id"]: c for c in cgs}
    mapped = sorted(c["id"] for c in cgs if c["tpc"] != "Unmapped")
    act = u.groupby("cgid")[[c for _, c, _k in MEASURES]].apply(lambda d: d.abs().to_numpy().sum())
    descs = u.drop_duplicates("cgid").set_index("cgid")["cgdesc"]
    ov = {}
    if overrides is not None:
        for _, r in overrides.iterrows():
            ov[int(r["Class Group ID"])] = {"tpc": str(r["TPC"]), "mcat": str(r["Major category"]),
                                            "cat": str(r["Category"]), "mix": str(r["Merchandise mix"])}
    rows = []
    for cid, desc in descs.items():
        if act.get(cid, 0) == 0:
            continue
        if cid in known and known[cid]["tpc"] != "Unmapped" and cid not in ov:
            c = known[cid]; how = "Class Group Index"
        else:
            if cid in ov:
                h = ov[cid]; how = "Override"
            else:
                arr = np.array(mapped); near = known[int(arr[np.argmin(np.abs(arr - cid))])]
                h = {"tpc": near["tpc"], "mcat": "Unmapped (MFP only)", "cat": "Unmapped (MFP only)",
                     "mix": infer_mix(desc, near["mix"])}
                how = "Inferred (nearest class group " + str(near["id"]) + ")"
            if cid in known:
                known[cid].update(h); c = known[cid]
            else:
                c = {"id": int(cid), "desc": desc, **h}; cgs.append(c); known[cid] = c
        rows.append({"Class Group ID": int(cid), "MFP description": desc, "Bridged by": how,
                     "TPC": c["tpc"], "Major category": c["mcat"], "Category": c["cat"], "Merchandise mix": c["mix"]})
    return cgs, pd.DataFrame(rows).sort_values("Class Group ID")


def build_mfp(upload_path, index_path, cgs, asat, overrides=None):
    weeks = read_calendar(index_path)
    u = read_upload(upload_path)
    cgs, table = bridge(u, cgs, overrides)
    cg_index = {c["id"]: i for i, c in enumerate(cgs)}
    wk_index = {w["code"]: i for i, w in enumerate(weeks)}
    u = u[u["wk"].isin(wk_index)]
    cols = [c for _, c, _k in MEASURES]
    u = u[u[cols].abs().sum(axis=1) > 0].copy()
    u["_w"] = u["wk"].map(wk_index); u["_c"] = u["cgid"].map(cg_index); u["_r"] = (u["rc"] == "Clearance").astype(int)
    u = u.dropna(subset=["_c"]).sort_values(["_c", "_r", "_w"])
    parts = [u["_w"].to_numpy("u1"), u["_r"].to_numpy("u1"), u["_c"].to_numpy("<u2")]
    vals = [np.rint(u[c].to_numpy()).astype("<i4").view(np.uint8).reshape(-1, 4).T.copy() for c in cols]
    raw = b"".join(p.tobytes() for p in parts + vals)
    asat_i = wk_index.get(asat)
    meta = {"n": int(len(u)), "weeks": weeks, "measures": [k for k, _c, _k in MEASURES],
            "stock": [k for k, _c, kind in MEASURES if kind == "stock"], "asat": asat_i}
    return cgs, meta, raw, table, u
