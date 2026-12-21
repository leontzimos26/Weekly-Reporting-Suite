"""MFP (merchandise financial plan) data for the Category report and WSSI pages.

Reads the MFP Upload extract (week x class group x regular/clearance, with
WP/LY/BD/CP measures) and the MFP index (calendar: season, quarter, month, week).
Class groups are bridged to the Class Group Index. Ones it doesn't hold are shown as
"Unmapped" (never guessed): add them to the Class Group Index to map them.
"""
import re

import numpy as np
import pandas as pd

try:
    from books import read_excel
except ImportError:  # imported as dashboard.<module> (tests)
    from dashboard.books import read_excel

# measure key -> (source column, kind); kind "flow" sums over weeks, "stock" is closing
MEASURES = []
for m, label, kind in [("s", "Sls inc Conc R", "flow"), ("gp", "2nd GP inc Conc $", "flow"),
                       ("dl", "Deals in 2nd GP $", "flow"), ("md", "Ttl MD R", "flow"),
                       ("in", "Int C", "flow"), ("st", "CSOH C", "stock")]:
    for v in ["ly", "bd", "cp", "ty"]:
        src = {"ty": "WP", "ly": "LY", "bd": "BD", "cp": "CP"}[v]
        MEASURES.append((f"{m}_{v}", f"BU {src} {label}", kind))
# Optional measures, used when the upload has them: sales units and closing stock units (WP and LY only) and sales at
# cost (all four versions; it replaces the cost of sales worked out from sales, 2nd GP and deals).
OPTIONAL = [(f"{m}_{v}", f"BU {src} {label}", kind) for m, label, kind, vs in
            [("u", "Sls U", "flow", ["ty", "ly"]), ("su", "CSOH U", "stock", ["ty", "ly"]), ("sc", "Sls C", "flow", ["ly", "bd", "cp", "ty"])]
            for v in vs for src in [{"ty": "WP", "ly": "LY", "bd": "BD", "cp": "CP"}[v]]]


def measures_of(u):
    """The required measures plus whichever optional ones the upload has."""
    return MEASURES + [m for m in OPTIONAL if m[1] in u.columns]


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


def _norm(v):
    return re.sub(r"[^a-z0-9]", "", str(v).lower()) if not pd.isna(v) else ""


def read_upload(path):
    """MFP upload, two layouts: the BigQuery view (headings on row 1: Week, Class Group ID, Regular or clearance, then
    the measures; one value per cell) and the cube export (a title row, headings on row 2, week and class group
    ("1234 NAME") filled down only on their first row)."""
    top = read_excel(path, header=None, nrows=2)
    first = [_norm(v) for v in top.iloc[0]]
    if "week" in first and any(h.startswith("classgroup") for h in first):
        u = read_excel(path)
        u.columns = [str(c).strip() for c in u.columns]
        n = [_norm(c) for c in u.columns]
        pick = lambda *ks: u.columns[next(i for i, h in enumerate(n) if h in ks)]
        u = u.rename(columns={pick("week"): "wk", pick("classgroupid", "classgroup"): "cg",
                              pick("regularorclearance", "regularclearance", "label", "type"): "rc"})
        hdr = None
    else:
        hdr = top.iloc[1].tolist()
        u = read_excel(path, header=None, skiprows=2)
        u.columns = ["wk", "cg", "rc"] + [str(c).strip() for c in hdr[3:]]
    if hdr is not None:  # the cube export fills week and class group down only on their first row
        u[["wk", "cg"]] = u[["wk", "cg"]].ffill()
    dup = u.columns.duplicated()
    if dup.any():  # a heading that appears twice: the first one is read
        print(f"WARNING: MFP Upload: headings repeated, first one used: {', '.join(sorted(set(map(str, u.columns[dup]))))}")
        u = u.loc[:, ~dup]
    for _, col, _k in MEASURES:
        if col not in u.columns:
            raise SystemExit(f"MFP Upload: no '{col}' column")
        u[col] = _num(u[col])
    # optional measures, matched on their heading ignoring case and spaces
    near = {_norm(c): c for c in u.columns}
    for _key, col, _k in OPTIONAL:
        c = near.get(_norm(col))
        if c is not None:
            try:
                u[col] = _num(u.pop(c) if c != col else u[col])
            except Exception as e:  # an optional column never stops the build
                print(f"WARNING: MFP Upload: '{c}' can't be read ({e}); left out")
                u = u.drop(columns=[x for x in (c, col) if x in u.columns])
    u["wk"] = u["wk"].astype(str).str.strip()
    # Regular or clearance: Regular / Clearance in any capitals, or short forms (Reg, Clr); anything else stops the build
    rc = u["rc"].astype(str).str.strip().str.lower()
    u["rc"] = np.where(rc.str.match(r"^(clear|clr)"), "Clearance", np.where(rc.str.match(r"^(reg|rglr)"), "Regular", u["rc"].astype(str).str.strip()))
    has = u[[c for _, c, _k in measures_of(u)]].abs().sum(axis=1) > 0
    odd = sorted(set(u.loc[has & ~u["rc"].isin(["Regular", "Clearance"]), "rc"]))
    if odd:
        raise SystemExit(f"MFP Upload: 'Regular or clearance' has values that are neither: {', '.join(odd[:5])}. Use Regular or Clearance.")
    ok = u["cg"].astype(str).str.match(r"^\s*\d+")
    if (has & ~ok).any():
        print(f"WARNING: MFP Upload: {int((has & ~ok).sum()):,} rows with figures but no class group ID skipped")
    u = u[ok].copy()
    u["cgid"] = u["cg"].astype(str).str.extract(r"^\s*(\d+)")[0].astype(int)
    u["cgdesc"] = u["cg"].astype(str).str.replace(r"^\s*\d+(\.0)?\s*", "", regex=True).str.strip()
    return u


# Class groups missing from the Class Group Index are reported as Unmapped rather than given a guessed hierarchy.
def unmapped(src):
    return {"gmd": "Unmapped", "tpc": "Unmapped", "mcat": f"Unmapped ({src} only)", "cat": f"Unmapped ({src} only)", "mix": "Unmapped", "remit": "Unmapped"}


def bridge(u, cgs):
    """Extend cgs (list of dicts from the Class Group Index) with MFP-only class groups.
    Returns (cgs, bridge_table)."""
    known = {c["id"]: c for c in cgs}
    act = u.groupby("cgid")[[c for _, c, _k in measures_of(u)]].apply(lambda d: d.abs().to_numpy().sum())
    descs = u.drop_duplicates("cgid").set_index("cgid")["cgdesc"]
    rows = []
    for cid, desc in descs.items():
        if act.get(cid, 0) == 0:
            continue
        if cid in known and known[cid]["tpc"] != "Unmapped":
            c = known[cid]; how = "Class Group Index"
        else:
            h = unmapped("MFP"); how = "Not in Class Group Index (unmapped)"
            if cid in known:
                known[cid].update(h); c = known[cid]
            else:
                c = {"id": int(cid), "desc": desc or str(cid), **h}; cgs.append(c); known[cid] = c
        rows.append({"Class Group ID": int(cid), "MFP description": desc or c.get("desc", ""), "Bridged by": how,
                     "GM Department": c.get("gmd", "Unmapped"), "TPC": c["tpc"], "Major category": c["mcat"], "Category": c["cat"], "Merchandise mix": c["mix"], "Remit": c.get("remit", "Unmapped")})
    return cgs, pd.DataFrame(rows).sort_values("Class Group ID")


def build_mfp(upload_path, index_path, cgs, asat):
    weeks = read_calendar(index_path)
    u = read_upload(upload_path)
    cgs, table = bridge(u, cgs)
    cg_index = {c["id"]: i for i, c in enumerate(cgs)}
    wk_index = {w["code"]: i for i, w in enumerate(weeks)}
    ms = measures_of(u)
    cols = [c for _, c, _k in ms]
    u = u[u[cols].abs().sum(axis=1) > 0]
    gone = sorted(set(u.loc[~u["wk"].isin(wk_index), "wk"]))
    u = u[u["wk"].isin(wk_index)].copy()
    if not len(u):
        raise SystemExit(f"MFP Upload: none of its weeks ({', '.join(gone[:3])}{' ...' if len(gone) > 3 else ''}) are in Index MFP, so the "
                         "MFP pages would be empty. Add the season's weeks to Index MFP and rebuild.")
    if gone:
        print(f"WARNING: MFP Upload: {len(gone)} weeks not in Index MFP skipped: {', '.join(gone[:10])}{' ...' if len(gone) > 10 else ''}")
    u["_w"] = u["wk"].map(wk_index); u["_c"] = u["cgid"].map(cg_index); u["_r"] = (u["rc"] == "Clearance").astype(int)
    u = u.dropna(subset=["_c"]).sort_values(["_c", "_r", "_w"])
    parts = [u["_w"].to_numpy("u1"), u["_r"].to_numpy("u1"), u["_c"].to_numpy("<u2")]
    vals = [np.rint(u[c].to_numpy()).astype("<i4").view(np.uint8).reshape(-1, 4).T.copy() for c in cols]
    raw = b"".join(p.tobytes() for p in parts + vals)
    asat_i = wk_index.get(asat)
    meta = {"n": int(len(u)), "weeks": weeks, "measures": [k for k, _c, _k in ms],
            "stock": [k for k, _c, kind in ms if kind == "stock"], "asat": asat_i}
    return cgs, meta, raw, table, u


# Aged health, BigQuery view layout (one heading row, class group ID only): heading -> column of the cube export layout
AGED_COLS = [(0, "Class Group"), (2, "Aged Stock Over 6Mths LY $"), (3, "Aged Stock Over 6Mths TY $"), (6, "Aged Stock Mix % LY"),
             (7, "Aged Stock Mix % TY"), (9, "Full Priced aged TY $"), (10, "Full Priced aged var $"), (12, "Full Priced TY mix %"),
             (13, "Clearance aged TY $"), (14, "Clearance aged var $"), (16, "Clearance TY mix %")]


def _aged_frame(path):
    """The aged health file as the cube export's 17 positional columns (0 class group, 1 name, 2 aged LY, 3 aged TY,
    6 / 7 aged mix LY / TY, 9 / 10 / 12 full price TY / var $ / mix, 13 / 14 / 16 clearance TY / var $ / mix).
    The BigQuery view has the eleven kept columns by name on row 1; the cube export has two heading rows."""
    top = read_excel(path, header=None, nrows=1)
    first = [_norm(v) for v in top.iloc[0]]
    if _norm("Aged Stock Over 6Mths TY $") in first:
        v = read_excel(path)
        n = {_norm(c): c for c in v.columns}
        a = pd.DataFrame({i: 0.0 for i in range(17)}, index=v.index)
        a[1] = ""
        for i, h in AGED_COLS:
            k = _norm(h) if _norm(h) in n else (_norm("Class Group ID") if i == 0 else None)
            if k is None or k not in n:
                raise SystemExit(f"Aged Health: no '{h}' column")
            a[i] = v[n[k]]
        return a
    return read_excel(path, header=None, skiprows=2)


def read_aged(path, cgs):
    """Aged Health extract (class group level): aged >6 months at cost, mix %, full price / clearance split.
    Total stock is implied from each row's aged mix % so mixes can be re-aggregated."""
    a = _aged_frame(path)
    a = a[pd.to_numeric(a[0], errors="coerce").notna() & (a[0].astype(str).str.strip() != "Total")].copy()
    a[0] = a[0].astype(float).astype(int)
    for c in range(2, 17):
        a[c] = pd.to_numeric(a[c], errors="coerce").fillna(0.0)
    imp = lambda n, m: np.where(a[m] != 0, a[n] / a[m].where(a[m] != 0, 1), 0.0)
    known = {c["id"]: i for i, c in enumerate(cgs)}
    rows, bridge_rows = [], []
    for k, r in enumerate(a.itertuples(index=False)):
        cid, desc = int(r[0]), ("" if pd.isna(r[1]) else str(r[1]).strip())
        if cid not in known or cgs[known[cid]]["tpc"] == "Unmapped":
            h = unmapped("aged")
            if cid in known:
                cgs[known[cid]].update(h)
            else:
                cgs.append({"id": cid, "desc": desc or str(cid), **h}); known[cid] = len(cgs) - 1
            how = "Not in Class Group Index (unmapped)"
        else:
            how = "Class Group Index"
        c = cgs[known[cid]]
        bridge_rows.append({"Class Group ID": cid, "Aged health description": desc or c.get("desc", ""), "Bridged by": how,
                            "GM Department": c.get("gmd", "Unmapped"), "TPC": c["tpc"],
                            "Major category": c["mcat"], "Category": c["cat"], "Merchandise mix": c["mix"], "Remit": c.get("remit", "Unmapped")})
        rows.append(known[cid])
    out = {"cg": rows,
           "a_ly": a[2].round(2).tolist(), "a_ty": a[3].round(2).tolist(),
           "s_ly": np.round(imp(2, 6), 2).tolist(), "s_ty": np.round(imp(3, 7), 2).tolist(),
           "fa_ty": a[9].round(2).tolist(), "fa_ly": (a[9] - a[10]).round(2).tolist(), "fs_ty": np.round(imp(9, 12), 2).tolist(),
           "ca_ty": a[13].round(2).tolist(), "ca_ly": (a[13] - a[14]).round(2).tolist(), "cs_ty": np.round(imp(13, 16), 2).tolist()}
    return cgs, out, pd.DataFrame(bridge_rows)


ASR_COLS = [("sohr", "SOH $"), ("sohu", "SOH Un"), ("sit", "SIT Un"), ("soa", "SOA Un"), ("soo", "SOO Un"),
            ("s13", "Sales Gross Un Last 13 Wks"), ("f13", "Repl Fcst Un (Next 13 Wk)"), ("skuloc", "Sku/Loc Count"), ("oos", "OOS Count")]


SKU_TPCS = {"B15", "B50", "B55"}  # Cosmetics, Homewares, Entertainment


def sku_level(tpc):
    """True for a TPC read at SKU level on the ASR tab: Cosmetics, Homewares and Entertainment (by code or name)."""
    t = str(tpc or "")
    m = re.match(r"\s*([A-Z]\d{2})", t)
    return bool(m and m.group(1) in SKU_TPCS) or bool(re.search(r"(?i)cosmetic|homeware|entertain", t))


def read_asr(path, cgs):
    """ASR Sku list detail: one row per SKU, national, with its style colour, quintile, names and measures. The older
    ASR OOS extract (style x location x quintile) still reads. Aggregated to style x quintile and location x class
    group x quintile so the page stays small."""
    raw = read_excel(path, header=None)
    head = ["" if pd.isna(h) else str(h).strip() for h in raw.iloc[0]]
    df = raw.iloc[1:].copy()
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    pos = {norm(h): i for i, h in enumerate(head) if h}
    def col(name):
        """The heading itself, else its ID column, else one starting with its first 14 letters and digits that isn't
        its LY or description column ("OOS Count LY" never stands in for "OOS Count")."""
        k = norm(name)
        if k in pos:
            return pos[k]
        if k + "id" in pos:
            return pos[k + "id"]
        near = [(h, i) for h, i in pos.items() if h.startswith(k[:14])]
        side = lambda h: h.endswith(("ly", "desc", "name", "description")) and not k.endswith(("ly", "desc", "name"))
        for h, i in sorted(near, key=lambda x: (side(x[0]), x[1])):
            return i
        raise KeyError(name)
    # Style, or Style Colour / SKU once the export is at style colour level (that heading wins when both are there)
    # with both, Style Colour is the key and SKU fills the rows it leaves blank, whichever comes first (but see SKU_TPCS)
    i_style = next((i for h, i in pos.items() if h.startswith(("stylecolour", "stylecolor"))), None)
    if i_style is None:
        i_style = next((i for h, i in pos.items() if h in ("sku", "skuid", "skucode")), None)
    if i_style is None:
        i_style = col("Style")
    try:  # a style colour level export has no location: everything sits on one "National" row
        i_loc = col("Location")
    except KeyError:
        i_loc = None
    i_q, i_cg = col("Quintile"), col("Class Group")
    def code(v):  # whole numbers without .0, anything else as written; blank -> NaN (dropped)
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return np.nan
        if isinstance(v, (int, np.integer)) or (isinstance(v, float) and v.is_integer()):
            return str(int(v))
        s = re.sub(r"\s+", " ", str(v)).strip()
        return (s[:-2] if re.fullmatch(r"\d+\.0", s) else s) or np.nan
    # the description and location name sit in the blank-headed column next to the code, when the export has them
    def beside(i, blank=""):
        if i is not None and i + 1 < len(head) and not head[i + 1]:
            return df[i + 1].fillna("").astype(str).str.strip()
        return blank
    style, desc = df[i_style].map(code), beside(i_style)
    # SKU joins to Style Colour: a file with both columns keys each row on whichever is filled
    for h, i in pos.items():
        if i != i_style and (h.startswith(("stylecolour", "stylecolor")) or h in ("sku", "skuid", "skucode")):
            other, gap = df[i].map(code), style.isna()
            style = style.where(~gap, other)
            if isinstance(desc, pd.Series) and isinstance(beside(i), pd.Series):
                desc = desc.where(~gap, beside(i))
    # Cosmetics, Homewares and Entertainment are always by SKU: their rows key on the SKU wherever it is filled,
    # even with a Style Colour beside it (the style data has them by SKU too)
    i_sku = next((i for h, i in pos.items() if h in ("sku", "skuid", "skucode")), None)
    if i_sku is not None and i_sku != i_style:
        sku_tpc = {c["id"] for c in cgs if sku_level(c.get("tpc"))}
        sku = df[i_sku].map(code)
        by_sku = pd.to_numeric(df[i_cg], errors="coerce").isin(sku_tpc)
        if "tpc" in pos:  # the SKU list has the TPC itself (15, 50, 55), so a class group missing from the index still keys right
            by_sku |= df[pos["tpc"]].map(code).map(lambda v: "B" + str(v).lstrip("Bb") in SKU_TPCS)
        use = by_sku & sku.notna()
        style = style.where(~use, sku)
        if isinstance(beside(i_sku), pd.Series):
            desc = (desc if isinstance(desc, pd.Series) else pd.Series(desc, index=df.index)).where(~use, beside(i_sku))
    text = lambda v: "" if pd.isna(v) else re.sub(r"\s+", " ", str(v)).strip()
    # the SKU list names its columns: SKU DESC describes the SKU, so it fills in only for rows keyed on the SKU; a
    # style colour takes the part before the colour and size ("Nancy FC 44808:Blush:12:B"), kept apart as a fallback
    alt = pd.Series("", index=df.index)
    i_sdesc = next((pos[k] for k in ("skudesc", "skudescription") if k in pos), None)
    if i_sku is not None and i_sdesc is not None:
        sd, on_sku = df[i_sdesc].map(text), style.eq(df[i_sku].map(code))
        desc = (desc if isinstance(desc, pd.Series) else pd.Series(desc, index=df.index))
        desc = desc.where(~(on_sku & desc.eq("")), sd)
        alt = sd.str.split(":").str[0].str.strip()
    # supplier name: beside the Supplier code, headed DESC (or blank)
    i_sup = pos.get("supplier")
    named = i_sup is not None and i_sup + 1 < len(head) and norm(head[i_sup + 1]) in ("", "desc", "supplierdesc")
    sup = df[i_sup + 1].map(text) if named else ""
    out = pd.DataFrame({"style": style, "desc": desc, "alt": alt, "sup": sup, "sku": df[i_sku].map(code) if i_sku is not None else None,
                        "loc": pd.to_numeric(df[i_loc], errors="coerce") if i_loc is not None else 0,
                        "locname": beside(i_loc) if i_loc is not None else "National",
                        "q": df[i_q].fillna("No quintile").astype(str).str.strip(), "cg": pd.to_numeric(df[i_cg], errors="coerce")})
    for k, name in ASR_COLS:
        out[k] = pd.to_numeric(df[col(name)], errors="coerce").fillna(0.0)
    out = out.dropna(subset=["style", "loc", "cg"])
    out[["loc", "cg"]] = out[["loc", "cg"]].astype(int)
    if out["style"].str.fullmatch(r"\d{1,15}").all():
        out["style"] = out["style"].astype("int64")
    known = {c["id"]: i for i, c in enumerate(cgs)}
    for cid in sorted(set(out["cg"]) - {c for c in known if cgs[known[c]]["tpc"] != "Unmapped"}):
        h = unmapped("ASR")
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
    lq = out.groupby(["loc", "ci", "qi"])[keys].sum().reset_index()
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
           "lq": {"l": lq["loc"].map(l_ix).tolist(), "c": lq["ci"].astype(int).tolist(), "q": lq["qi"].tolist(), **pack(lq)}}
    asr["hasLoc"] = i_loc is not None
    asr["bySku"] = i_loc is None and bool(out["sku"].notna().all()) and not out["sku"].duplicated().any()  # one row per SKU
    return cgs, asr, out


# OOS by location (MYER OOS LOCATION): location x class group x supplier x brand x quintile, TY and LY.
# key -> heading; read by name (letters and digits only, so "%"/"$" and spacing don't matter)
OL_COLS = [("sk", "Sku Count"), ("sl", "Sku/Loc Count"), ("sk_ly", "SKU Count LY"), ("sl_ly", "Sku/Loc Count LY"),
           ("oos", "OOS Count"), ("oos_ly", "OOS Count LY"), ("su", "Sales Gross Un"), ("sohr", "SOH $"), ("sohu", "SOH Un"),
           ("sit", "SIT Un"), ("soo", "SOO Un"), ("soa", "SOA Un"), ("wac", "SOH WAC $"),
           ("r13", "13 Wk Avg Gross Sales Un / Sku Loc"), ("aged", "Aged SOH WAC $ (>=26Wks)")]
OL_DIMS = ["Location ID", "Location DESC", "Region", "Class Group ID", "Supplier DESC", "Brand ID", "Quintile"]  # location (or region) and brand optional


def read_oos_location(path, cgs):
    """Returns (cgs, ol): rows with any figure, as columns; dims are indexes into the lists in ol."""
    raw = read_excel(path, header=None)
    norm = lambda s: re.sub(r"[^a-z0-9]", "", str(s).lower()) if not pd.isna(s) else ""
    head = [norm(h) for h in raw.iloc[0]]
    body = 1
    # two heading rows (group headings over the measure names, as the OOS Data cube exports): the second row wins
    if len(raw) > 1 and "skuloccount" not in head and "skuloccount" in [norm(h) for h in raw.iloc[1]]:
        head = [norm(b) or a for a, b in zip(head, raw.iloc[1])]
        body = 2
    def col(name):
        k = norm(name)
        if k in head:
            return head.index(k)
        for i, h in enumerate(head):  # "Quintile SHORT_DESC" and the like
            if h.startswith(k):
                return i
        raise KeyError(f"MYER OOS LOCATION: no '{name}' column")
    def has(name):
        try:
            return col(name) is not None
        except KeyError:
            return False
    df = raw.iloc[body:]
    has_loc = has("Location ID")  # without it the file is by region, or national (class group x supplier x brand x quintile)
    # by region (no locations): a region name column ("Region", "Region DESC", ...) or a Region ID (named from the store index)
    rn = next((i for i, h in enumerate(head) if h in ("region", "regiondesc", "regionname", "regionshortdesc", "regiondescription", "regionlongdesc")), None)
    ri = next((i for i, h in enumerate(head) if h in ("regionid", "regioncode")), None)
    has_reg = not has_loc and (rn is not None or ri is not None)
    out = pd.DataFrame({"loc": pd.to_numeric(df[col("Location ID")], errors="coerce") if has_loc else 0,
                        "locname": (df[col("Location DESC")].fillna("").astype(str).str.strip() if has("Location DESC") else "") if has_loc else "National",
                        "cg": pd.to_numeric(df[col("Class Group ID")], errors="coerce"),
                        "sup": df[col("Supplier DESC")].fillna("").astype(str).str.strip().replace("", "Unknown supplier"),
                        "brand": df[col("Brand ID")].fillna("").astype(str).str.strip() if has("Brand ID") else "",
                        "q": df[col("Quintile")].fillna("No quintile").astype(str).str.strip()})
    if has_reg:
        def txt(i):
            v = df.iloc[:, i]
            n = pd.to_numeric(v, errors="coerce")  # a whole-number ID reads as "10", not "10.0"
            return v.where(n.isna() | (n % 1 != 0), n.astype("Float64").astype(str).str.replace(r"\.0$", "", regex=True)).fillna("").astype(str).str.strip()
        name = txt(rn) if rn is not None else pd.Series("", index=df.index)
        out["reg"] = name.where(name != "", txt(ri) if ri is not None else "").replace("", "No region")
    for k, name in OL_COLS:
        out[k] = pd.to_numeric(df[col(name)], errors="coerce").fillna(0.0) if (k != "aged" or norm(name) in head) else 0.0
    out = out.dropna(subset=["loc", "cg"])
    out = out[out[[k for k, _ in OL_COLS]].abs().sum(axis=1) > 0]
    out[["loc", "cg"]] = out[["loc", "cg"]].astype(int)
    # average weekly units over the last 13 weeks: the "per Sku Loc" figure is per sku (Sku Count) over 13 weeks,
    # as 13 Wk Avg WksCover = SOH Un / (that x Sku Count / 13)
    # The "/ Sku Loc" divisor has been per sku in one export and per sku/loc in another: use whichever
    # reproduces the file's own 13 Wk Avg WksCover (SOH Un / weekly units), else per sku
    out["w13"] = out["r13"] * out["sk"] / 13
    if has("13 Wk Avg WksCover"):
        wc = pd.to_numeric(df[col("13 Wk Avg WksCover")], errors="coerce").reindex(out.index)
        ok = (wc > 0) & (out["sohu"] > 0) & (out["r13"] > 0)
        if ok.any():
            err = lambda w: ((out.loc[ok, "sohu"] / w[ok]) / wc[ok] - 1).abs().median()
            alt = out["r13"] * out["sl"] / 13
            if err(alt) < err(out["w13"]):
                out["w13"] = alt
    known = {c["id"]: i for i, c in enumerate(cgs)}
    for cid in sorted(set(out["cg"]) - {c for c in known if cgs[known[c]]["tpc"] != "Unmapped"}):
        h = unmapped("OOS location")
        if cid in known:
            cgs[known[cid]].update(h)
        else:
            cgs.append({"id": int(cid), "desc": str(cid), **h}); known[cid] = len(cgs) - 1
    locs = out.groupby("loc")["locname"].first()
    lix = {l: i for i, l in enumerate(locs.index)}
    qs, sups, brands = sorted(out["q"].unique()), sorted(out["sup"].unique()), sorted(out["brand"].unique())
    ix = lambda vals: {v: i for i, v in enumerate(vals)}
    qi, si, bi = ix(qs), ix(sups), ix(brands)
    ol = {"q": qs, "sups": sups, "brands": brands, "lid": [int(l) for l in locs.index], "lname": locs.tolist(),
          "l": out["loc"].map(lix).tolist(), "c": out["cg"].map(known).tolist(), "p": out["sup"].map(si).tolist(),
          "b": out["brand"].map(bi).tolist(), "qq": out["q"].map(qi).tolist(), "n": len(out), "hasLoc": has_loc}
    if has_reg:  # region names as the file gives them; build_dashboard matches them to the store index's regions
        regs = sorted(out["reg"].unique())
        ol["reg"], ol["r"] = regs, out["reg"].map(ix(regs)).tolist()
    for k in [k for k, _ in OL_COLS if k != "r13"] + ["w13"]:
        v = out[k].to_numpy()
        ol[k] = np.round(v, 1).tolist() if k == "w13" else np.round(v).astype(int).tolist()
    return cgs, ol
