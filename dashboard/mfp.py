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


def read_aged(path, cgs):
    """Aged Health extract (class group level): aged >6 months at cost, mix %, full price / clearance split.
    Total stock is implied from each row's aged mix % so mixes can be re-aggregated."""
    a = pd.read_excel(path, header=None, skiprows=2, engine="calamine")
    a = a[pd.to_numeric(a[0], errors="coerce").notna() & (a[0].astype(str).str.strip() != "Total")].copy()
    a[0] = a[0].astype(float).astype(int)
    for c in range(2, 17):
        a[c] = pd.to_numeric(a[c], errors="coerce").fillna(0.0)
    imp = lambda n, m: np.where(a[m] != 0, a[n] / a[m].where(a[m] != 0, 1), 0.0)
    known = {c["id"]: i for i, c in enumerate(cgs)}
    mapped = sorted(c["id"] for c in cgs if c["tpc"] != "Unmapped")
    rows, bridge_rows = [], []
    for k, r in enumerate(a.itertuples(index=False)):
        cid, desc = int(r[0]), str(r[1]).strip()
        if cid not in known or cgs[known[cid]]["tpc"] == "Unmapped":
            arr = np.array(mapped); near = cgs[known[int(arr[np.argmin(np.abs(arr - cid))])]]
            h = {"tpc": near["tpc"], "mcat": "Unmapped (aged only)", "cat": "Unmapped (aged only)", "mix": infer_mix(desc, near["mix"])}
            if cid in known:
                cgs[known[cid]].update(h)
            else:
                cgs.append({"id": cid, "desc": desc, **h}); known[cid] = len(cgs) - 1
            how = f"Inferred (nearest class group {near['id']})"
        else:
            how = "Class Group Index"
        c = cgs[known[cid]]
        bridge_rows.append({"Class Group ID": cid, "Aged health description": desc, "Bridged by": how, "TPC": c["tpc"],
                            "Major category": c["mcat"], "Category": c["cat"], "Merchandise mix": c["mix"]})
        rows.append(known[cid])
    out = {"cg": rows,
           "a_ly": a[2].round(2).tolist(), "a_ty": a[3].round(2).tolist(),
           "s_ly": np.round(imp(2, 6), 2).tolist(), "s_ty": np.round(imp(3, 7), 2).tolist(),
           "fa_ty": a[9].round(2).tolist(), "fa_ly": (a[9] - a[10]).round(2).tolist(), "fs_ty": np.round(imp(9, 12), 2).tolist(),
           "ca_ty": a[13].round(2).tolist(), "ca_ly": (a[13] - a[14]).round(2).tolist(), "cs_ty": np.round(imp(13, 16), 2).tolist()}
    return cgs, out, pd.DataFrame(bridge_rows)


ASR_COLS = [("sohr", "SOH $"), ("sohu", "SOH Un"), ("sit", "SIT Un"), ("soa", "SOA Un"), ("soo", "SOO Un"),
            ("s13", "Sales Gross Un Last 13 Wks"), ("f13", "Repl Fcst Un (Next 13 Wk)"), ("skuloc", "Sku/Loc Count"), ("oos", "OOS Count")]


def read_asr(path, cgs):
    """ASR / OOS extract (style x location x quintile). Aggregated to style x quintile and
    location x class group x quintile so the page stays small."""
    raw = pd.read_excel(path, header=None, engine="calamine")
    head = ["" if pd.isna(h) else str(h).strip() for h in raw.iloc[0]]
    df = raw.iloc[1:].copy()
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    pos = {norm(h): i for i, h in enumerate(head) if h}
    def col(name):
        k = norm(name)
        for h, i in pos.items():
            if h.startswith(k[:14]):
                return i
        raise KeyError(name)
    i_style, i_loc, i_q, i_cg = col("Style"), col("Location"), col("Quintile"), col("Class Group")
    out = pd.DataFrame({"style": pd.to_numeric(df[i_style], errors="coerce"), "desc": df[i_style + 1].fillna("").astype(str).str.strip(),
                        "loc": pd.to_numeric(df[i_loc], errors="coerce"), "locname": df[i_loc + 1].fillna("").astype(str).str.strip(),
                        "q": df[i_q].fillna("No quintile").astype(str).str.strip(), "cg": pd.to_numeric(df[i_cg], errors="coerce")})
    for k, name in ASR_COLS:
        out[k] = pd.to_numeric(df[col(name)], errors="coerce").fillna(0.0)
    out = out.dropna(subset=["style", "loc", "cg"])
    out[["style", "loc", "cg"]] = out[["style", "loc", "cg"]].astype(int)
    known = {c["id"]: i for i, c in enumerate(cgs)}
    mapped = sorted(c["id"] for c in cgs if c["tpc"] != "Unmapped")
    for cid in sorted(set(out["cg"]) - {c for c in known if cgs[known[c]]["tpc"] != "Unmapped"}):
        arr = np.array(mapped); near = cgs[known[int(arr[np.argmin(np.abs(arr - cid))])]]
        h = {"tpc": near["tpc"], "mcat": "Unmapped (ASR only)", "cat": "Unmapped (ASR only)", "mix": near["mix"]}
        if cid in known:
            cgs[known[cid]].update(h)
        else:
            cgs.append({"id": int(cid), "desc": str(cid), **h}); known[cid] = len(cgs) - 1
    qs = sorted(out["q"].unique())
    out["qi"] = out["q"].map({q: i for i, q in enumerate(qs)})
    out["ci"] = out["cg"].map(known)
    keys = [k for k, _ in ASR_COLS]
    styles = out.groupby("style").agg(desc=("desc", "first"), ci=("ci", "first")).reset_index()
    s_ix = {s: i for i, s in enumerate(styles["style"])}
    sq = out.groupby(["style", "qi"])[keys].sum().reset_index()
    locs = out.groupby("loc").agg(name=("locname", "first")).reset_index()
    l_ix = {l: i for i, l in enumerate(locs["loc"])}
    out["tpc"] = out["ci"].map(lambda i: cgs[int(i)]["tpc"])
    tpcs = sorted(out["tpc"].unique())
    lq = out.groupby(["loc", "tpc", "qi"])[keys].sum().reset_index()
    def pack(frame):
        d = {}
        for k in keys:
            v = frame[k].to_numpy()
            d[k] = np.round(v, 1).tolist() if k in ("sohr", "f13") else v.astype(int).tolist()
        return d
    asr = {"q": qs,
           "styles": {"code": styles["style"].tolist(), "desc": styles["desc"].tolist(), "cg": styles["ci"].astype(int).tolist()},
           "sq": {"s": sq["style"].map(s_ix).tolist(), "q": sq["qi"].tolist(), **pack(sq)},
           "locs": {"id": locs["loc"].tolist(), "name": locs["name"].tolist()},
           "tpcs": tpcs, "lq": {"l": lq["loc"].map(l_ix).tolist(), "t": lq["tpc"].map({t: i for i, t in enumerate(tpcs)}).tolist(), "q": lq["qi"].tolist(), **pack(lq)}}
    return cgs, asr, out
