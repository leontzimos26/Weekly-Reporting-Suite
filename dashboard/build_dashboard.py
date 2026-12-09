#!/usr/bin/env python3
"""Build the self-contained weekly reporting dashboard (one HTML file).

Inputs (Excel exports, header row on row 3 for the two data extracts):
  --location     LOCATION INFO.xlsx   location x class group x brand x product type x NCV
  --style        STYLE INFO.xlsx      style-level extract (national, no location)
  --class-index  Class Group Index.xlsx  merchandise hierarchy per class group
  --store-index  Store Index.xlsx        region / cluster / store type per location

All aggregation and ratio maths (sell-through, variances, MD %, GP %) happen in
the browser so every filter combination recalculates correctly. This script only
cleans, encodes and compresses the data into the page.

Usage:
  python build_dashboard.py --location "LOCATION INFO.xlsx" --style "STYLE INFO.xlsx" \
      --class-index "Class Group Index.xlsx" --store-index "Store Index.xlsx" \
      --out weekly_dashboard.html [--season "Summer 26" --week "Week 6"] [--password ... | env DASHBOARD_PASSWORD]
"""
import argparse
import base64
import datetime as dt
import gzip
import json
import re
import os
import pathlib

import numpy as np
import pandas as pd

HERE = pathlib.Path(__file__).resolve().parent
NO_COLOUR = "No NCV"

# Metric order inside the binary fact table. $ values are stored in cents.
FACT_METRICS = [
    ("su", "Sales Un", False),
    ("su_ly", "Sales Un Comp LY", False),
    ("su_h", "Sales Un HTD", False),
    ("su_h_ly", "Sales Un HTD LY", False),
    ("s", "Sales $", True),
    ("s_ly", "Sales $ Comp LY", True),
    ("sh", "Sales $ HTD", "dollars"),
    ("sh_ly", "Sales $ HTD LY", "dollars"),
    ("md", "MD $", True),
    ("mdh", "MD $ HTD", "dollars"),
    ("md_ly", "MD $ LY", True),
    ("mdh_ly", "MD $ HTD LY", "dollars"),
    ("gp", "2nd GP $", True),
    ("gp_ly", "2nd GP $ Comp LY", True),
    ("gp_h", "2nd GP $ HTD", "dollars"),
    ("gp_h_ly", "2nd GP $ HTD LY", "dollars"),
    ("sohu", "SOH Un", False),
    ("sohu_ly", "SOH Un Comp LY", False),
    ("dem", "Demand Un", False),
    ("dem_ly", "Demand Un Comp LY", False),
    ("dem_h", "Demand Un HTD", False),
    ("dem_h_ly", "Demand Un HTD LY", False),
    # HTD and stock values are stored in whole dollars (cents add size, not insight)
    ("wac", "SOH WAC $", "dollars"),
    ("wac_ly", "SOH WAC $ Comp LY", "dollars"),
]
STYLE_METRICS = [
    ("su", "Sales Un", False),
    ("suh", "Sales Un HTD", False),
    ("sohu", "SOH Un", False),
    ("s", "Sales $", True),
    ("sh", "Sales $ HTD", True),
    ("md", "MD $", True),
    ("mdh", "MD $ HTD", True),
    ("gp", "2nd GP $", True),
    ("gph", "2nd GP $ HTD", True),
    ("wac", "SOH WAC $", True),
    ("sohr", "SOH $", True),
    ("s_ly", "Sales $ Comp LY", True),
    ("shly", "Sales $ HTD LY", True),
    ("sohu_ly", "SOH Un Comp LY", False),
    ("aged", "Aged >6Mth SOH WAC $", True),
    ("osu", "Online Sales Un", False),
    ("su_ly", "Sales Un Comp LY", False),
    ("suhly", "Sales Un HTD LY", False),
    ("osd", "Online Sales $", True),
    ("oshd", "Online Sales $ HTD", True),
]


def read_extract(path):
    df = pd.read_excel(path, header=2, engine="calamine")
    return df


def style_key_label(heading):
    """The 7th column of the style export is Style, or Style Colour once the export is at style colour level."""
    return "Style colour" if re.sub(r"[^a-z]", "", str(heading).lower()).startswith(("stylecol", "stylecolor")) else "Style"


def style_codes(series):
    """Style (or style colour) codes as text: whole numbers without a trailing .0, anything else as written."""
    def one(v):
        if v is None or (isinstance(v, float) and np.isnan(v)):
            return ""
        if isinstance(v, (int, np.integer)) or (isinstance(v, float) and v.is_integer()):
            return str(int(v))
        s = re.sub(r"\s+", " ", str(v)).strip()
        return s[:-2] if re.fullmatch(r"\d+\.0", s) else s
    return series.map(one)


def read_style_extract(path):
    sty = read_extract(path)
    key_label = style_key_label(sty.columns[6])
    sty.columns = ["cg", "CG DESC", "Brand", "Supplier ID", "Supplier", "Clearance Cycle",
                   "Style", "Style DESC"] + list(sty.columns[8:])
    sty.attrs["key_label"] = key_label
    classifications = {"Product Type": "pt", "Primary Colour": "Primary Colour", "Supplier Colour": "Supplier Colour"}
    return sty.rename(columns={name if name in sty.columns else f"{name} ID": target
                               for name, target in classifications.items()})


def ncv_colour(label):
    label = str(label)
    if "-" in label:
        return label.rsplit("-", 1)[1].strip().title()
    return NO_COLOUR


def clean_str(v, blank="(blank)"):
    if v is None or (isinstance(v, float) and np.isnan(v)):
        return blank
    s = str(v).strip()
    return s if s and s != "0" else blank


def class_index(cgi):
    """The Class Group Index, one row per class group code (index: the code as an int).

    The code is the key everywhere; names and the hierarchy only ever come from here, so a renamed class group
    just shows its new name. The first nine columns are positional; Remit is optional and found by its heading,
    so files without it still build (every class group is then "Unmapped" for Remit). Rows without a numeric
    code (blank rows, a Total row) are skipped, a code saved as text ("1234") counts as 1234, and a code listed
    twice keeps its first row."""
    remit_col = next((c for c in cgi.columns if str(c).strip().lower() == "remit"), None)
    remit = cgi[remit_col] if remit_col is not None else pd.Series([None] * len(cgi), index=cgi.index)
    cgi = cgi.iloc[:, :9].copy()
    cgi.columns = ["id", "desc", "tpc_id", "tpc", "cat_id", "cat", "mcat_id", "mcat", "mix"]
    cgi["remit"] = remit.to_numpy()
    ids = pd.to_numeric(cgi["id"].map(lambda v: str(v).strip() if isinstance(v, str) else v), errors="coerce")
    keep = ids.notna() & (ids == ids.round())
    cgi = cgi[keep].assign(id=ids[keep].astype("int64"))
    dup = sorted(set(cgi.loc[cgi["id"].duplicated(), "id"]))
    if dup:
        print(f"class group index: {len(dup)} code{'s' if len(dup) > 1 else ''} listed more than once, first row used: "
              f"{', '.join(map(str, dup[:10]))}{' ...' if len(dup) > 10 else ''}")
    return cgi.drop_duplicates("id").set_index("id")


def scale_of(money):
    return 100 if money is True else 1


def zigzag_planes(a):
    """int32 -> zigzag (small negatives stay small), then byte planes (all low bytes, then the next...): gzips far tighter."""
    a = np.asarray(a, dtype="<i4")
    z = ((a << 1) ^ (a >> 31)).view("<u4")
    return z.view(np.uint8).reshape(-1, 4).T.copy()

STYLE_INBOUND = [("sit", "SIT Un"), ("soo", "SOO Un")]  # optional columns of the style export


def pack_styles(styles):
    """Style data as a JSON head (names, descriptions, lookups) plus every whole-number column as zigzag byte planes;
    the style codes go in as differences from the row before (they are nearly sorted). The page reverses this."""
    n = styles["n"]
    cols, delta, planes = [], ["style"], []
    for k, v in styles.items():
        if not (isinstance(v, list) and len(v) == n and n and all(type(x) is int for x in v)):
            continue
        a = np.asarray(v, dtype=np.int64)
        if k in delta:
            a = np.diff(a, prepend=0)
        if a.min(initial=0) < -2**31 or a.max(initial=0) >= 2**31:
            if k in delta:
                continue  # e.g. long style colour codes: kept as JSON numbers
            raise ValueError(f"style column {k} out of range")
        cols.append(k); planes.append(zigzag_planes(a.astype("<i4")))
    head = {k: v for k, v in styles.items() if k not in cols}
    head["_cols"], head["_delta"] = cols, [k for k in delta if k in cols]
    hj = json.dumps(head, separators=(",", ":")).encode()
    return b"SBIN" + len(hj).to_bytes(4, "little") + hj + b"".join(p.tobytes() for p in planes)


def to_int32(series, money):
    vals = series.to_numpy(dtype="float64")
    vals = np.round(vals * scale_of(money))
    if np.abs(vals).max(initial=0) >= 2**31:
        raise ValueError(f"value overflow in {series.name}")
    return vals.astype("<i4")


def encrypt_payload(password, parts, iterations=250_000, extra=None):
    """AES-256-GCM over length-prefixed parts, key from PBKDF2-SHA256(password).
    extra: bytes encrypted on their own with the same key and a fresh IV (a file loaded later, e.g. the style data);
    returns (enc, ciphertext) then, with the IV in enc["xiv"]."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    salt, iv = os.urandom(16), os.urandom(12)
    key = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations).derive(password.encode())
    blob = b"".join(len(p).to_bytes(4, "big") + p for p in parts)
    data = AESGCM(key).encrypt(iv, blob, None)
    e = lambda x: base64.b64encode(x).decode("ascii")
    enc = {"salt": e(salt), "iv": e(iv), "iter": iterations, "data": e(data)}
    if extra is None:
        return enc
    xiv = os.urandom(12)
    enc["xiv"] = e(xiv)
    return enc, AESGCM(key).encrypt(xiv, extra, None)


def data_uri(path):
    return "data:image/png;base64," + base64.b64encode(pathlib.Path(path).read_bytes()).decode("ascii")


def upload_rules():
    """What each upload must contain, for the Data refresh page to check a file before the rebuild starts.
    row = the heading row (1-based); cols = headings read by name ("A|B" = either); min = columns read by position;
    prefix = headings matched on their first N letters and digits (the ASR reader); sheet = a sheet read by name;
    opt = optional headings [heading, expected after, what waits on it]: missing ones only warn."""
    from mfp import MEASURES, ASR_COLS
    return {
        "location": {"row": 3, "cols": ["Location ID", "Location DESC", "Class Group ID", "Class Group DESC", "Brand ID",
                                        "Product Type ID", "NCV ID"] + [c for _, c, _ in FACT_METRICS], "ids": ["Location ID", "Class Group ID"]},
        "style": {"row": 3, "min": 8, "cols": ["Product Type|Product Type ID", "Primary Colour|Primary Colour ID",
                                               "Supplier Colour|Supplier Colour ID"] + [c for _, c, _ in STYLE_METRICS]},
        "mfp": {"row": 2, "cols": [c for _, c, _ in MEASURES]},
        "aged": {"row": 2, "min": 17},
        "asr": {"row": 1, "prefix": 14, "cols": ["Style", "Quintile", "Class Group"] + [c for _, c in ASR_COLS]},
        "oos_loc": {"row": 1, "cols": ["Class Group ID", "Supplier DESC", "Quintile SHORT_DESC|Quintile"]},
        "promo": {"row": 1, "cols": ["Season", "Week", "OFFER name", "tpc_name", "business_name", "start_date", "end_date", "online"]},
        "cs": {"row": 1, "cols": ["Day", "Class Group", "Week", "Customer Spend $", "Customer Spend $ POS|B&M", "Customer Spend $ ORDERS|Online Spend"], "ids": ["Class Group"],
               "opt": [["Parent Brand", "Weekday", "the Consumer Spend Merchandise view's Brand level stays off until the export has it."]]},
        "class_index": {"row": 1, "min": 9, "ids": 0},
        "store_index": {"row": 1, "min": 10, "ids": 0},
        "mfp_index": {"row": 2, "min": 5, "sheet": "Sheet1"},
        "mfp_bridge": {"row": 1, "cols": ["Class Group ID", "TPC", "Major category", "Category", "Merchandise mix"]},
    }


def build(args):
    loc = read_extract(args.location)
    sty = read_style_extract(args.style)
    cgi = pd.read_excel(args.class_index, engine="calamine")
    sti = pd.read_excel(args.store_index, engine="calamine")

    # ---- dimensions -------------------------------------------------------
    loc = loc.rename(columns={"Location ID": "loc", "Class Group ID": "cg", "Brand ID": "brand",
                              "Product Type ID": "pt", "NCV ID": "ncv"})
    loc["brand"] = loc["brand"].map(clean_str)
    loc["pt"] = loc["pt"].map(clean_str)
    loc["ncv"] = loc["ncv"].map(lambda v: clean_str(v, "No NCV"))
    loc["colour"] = loc["ncv"].map(ncv_colour)

    sty["brand"] = sty["Brand"].map(clean_str)
    sty["pt"] = sty["pt"].map(clean_str)
    sty["colour"] = sty["Clearance Cycle"].map(
        lambda v: NO_COLOUR if clean_str(v) in ("No Clearance Cycle Label", "(blank)") else clean_str(v).title())

    # class groups (names and merch hierarchy from the Class Group Index, keyed on the class group code)
    cgi = class_index(cgi)
    cg_ids = sorted(set(cgi.index) | set(loc["cg"]) | set(sty["cg"]))
    cg_desc_fallback = dict(zip(loc["cg"], loc["Class Group DESC"]))
    cgs = []
    for cid in cg_ids:
        if cid in cgi.index:
            r = cgi.loc[cid]
            cgs.append({"id": int(cid), "desc": clean_str(r["desc"]),
                        "tpc": f'{clean_str(r["tpc_id"])} {clean_str(r["tpc"])}',
                        "mcat": clean_str(r["mcat"]), "cat": clean_str(r["cat"]),
                        "mix": clean_str(r["mix"]), "remit": clean_str(r["remit"], "Unmapped")})
        else:
            cgs.append({"id": int(cid), "desc": clean_str(cg_desc_fallback.get(cid)),
                        "tpc": "Unmapped", "mcat": "Unmapped", "cat": "Unmapped", "mix": "Unmapped", "remit": "Unmapped"})
    cg_index = {c["id"]: i for i, c in enumerate(cgs)}

    # locations (regions etc. from the Store Index; first block of columns)
    sti = sti.iloc[:, :6].join(sti.iloc[:, 8:10])
    sti.columns = ["id", "name", "type", "region_id", "region", "cluster", "fulfil", "dj"]
    sti = sti.drop_duplicates("id").set_index("id")
    loc_names = dict(zip(loc["loc"], loc["Location DESC"]))
    loc_ids = sorted(set(loc["loc"]))
    locs = []
    for lid in loc_ids:
        if lid in sti.index:
            r = sti.loc[lid]
            locs.append({"id": int(lid), "name": clean_str(r["name"]), "type": clean_str(r["type"]),
                         "region": clean_str(r["region"]), "cluster": clean_str(r["cluster"], "Unclustered"),
                         "fulfil": clean_str(r["fulfil"], "Not fulfilment"), "dj": clean_str(r["dj"], "Other")})
        else:
            locs.append({"id": int(lid), "name": clean_str(loc_names.get(lid)), "type": "Unmapped",
                         "region": "Unmapped", "cluster": "Unmapped", "fulfil": "Unmapped", "dj": "Unmapped"})
    loc_index = {l["id"]: i for i, l in enumerate(locs)}

    brands = sorted(set(loc["brand"]) | set(sty["brand"]), key=str.lower)
    pts = sorted(set(loc["pt"]) | set(sty["pt"]), key=str.lower)
    colours = sorted(set(loc["colour"]) | set(sty["colour"]), key=lambda c: (c == NO_COLOUR, c))
    ncvs = sorted(set(loc["ncv"]))
    b_ix = {v: i for i, v in enumerate(brands)}
    p_ix = {v: i for i, v in enumerate(pts)}
    c_ix = {v: i for i, v in enumerate(colours)}
    n_ix = {v: i for i, v in enumerate(ncvs)}

    # ---- fact table -------------------------------------------------------
    mcols = [c for _, c, _ in FACT_METRICS]
    loc = loc[loc[mcols].abs().sum(axis=1) > 0]
    # sort so neighbouring rows look alike; compresses far better
    loc = loc.assign(_cg=loc["cg"].map(cg_index), _b=loc["brand"].map(b_ix), _p=loc["pt"].map(p_ix),
                     _n=loc["ncv"].map(n_ix), _l=loc["loc"].map(loc_index))
    loc = loc.sort_values(["_cg", "_b", "_p", "_n", "_l"]).reset_index(drop=True)
    n = len(loc)
    parts = [
        loc["loc"].map(loc_index).to_numpy("<u2"),
        loc["cg"].map(cg_index).to_numpy("<u2"),
        loc["brand"].map(b_ix).to_numpy("<u2"),
        loc["pt"].map(p_ix).to_numpy("<u2"),
        loc["ncv"].map(n_ix).to_numpy("<u2"),
    ]
    # metrics: int32, zigzag and byte-shuffled (all low bytes, then next bytes...) for compression
    parts += [zigzag_planes(to_int32(loc[c], money)) for _, c, money in FACT_METRICS]
    fact_raw = b"".join(p.tobytes() for p in parts)

    # ---- aged stock (NCV page) -------------------------------------------
    # Only the style extract carries ageing, and it has no location, so it is
    # summarised nationally by class group x brand x product type x NCV colour.
    ag = sty.groupby(["cg", "brand", "pt", "colour"])[["Aged >6Mth SOH WAC $", "SOH WAC $"]].sum()
    ag = ag[ag.abs().sum(axis=1) > 0].reset_index()
    aged = {
        "cg": ag["cg"].map(cg_index).tolist(), "brand": ag["brand"].map(b_ix).tolist(),
        "pt": ag["pt"].map(p_ix).tolist(), "colour": ag["colour"].map(c_ix).tolist(),
        "aged": ag["Aged >6Mth SOH WAC $"].round().astype(int).tolist(),
        "wac": ag["SOH WAC $"].round().astype(int).tolist(),
    }

    # ---- styles (Top 100 page) -------------------------------------------
    # styles that sold, or hold stock (Top 100 can rank by SOH units, SOH cost or aged stock cost)
    keep = sty[["Sales Un", "Sales $", "Sales $ HTD", "2nd GP $", "2nd GP $ HTD", "Sales Un HTD",
                "SOH Un", "SOH WAC $", "Aged >6Mth SOH WAC $"]].abs().sum(axis=1) > 0
    for _, c in STYLE_INBOUND:  # stock still to arrive keeps a style too
        if c in sty.columns:
            keep |= pd.to_numeric(sty[c], errors="coerce").fillna(0).abs() > 0
    sty = sty[keep].reset_index(drop=True)
    sty["_code"] = style_codes(sty["Style"])
    sty = sty[sty["_code"] != ""].reset_index(drop=True)
    codes_out = [int(c) for c in sty["_code"]] if sty["_code"].str.fullmatch(r"-?\d{1,15}").all() else sty["_code"].tolist()
    sup = sorted(set(sty["Supplier"].map(clean_str)))
    s_ix = {v: i for i, v in enumerate(sup)}
    pcol = sorted(set(sty["Primary Colour"].map(clean_str)))
    pc_ix = {v: i for i, v in enumerate(pcol)}
    scol = sorted(set(sty["Supplier Colour"].map(clean_str)))
    sc_ix = {v: i for i, v in enumerate(scol)}
    styles = {
        "n": len(sty),
        # style, or style colour when the export has that heading: whole numbers when every code is one, else text
        "style": codes_out,
        "key": sty.attrs.get("key_label", "Style"),
        "desc": sty["Style DESC"].map(clean_str).tolist(),
        "cg": sty["cg"].map(cg_index).tolist(),
        "brand": sty["brand"].map(b_ix).tolist(),
        "pt": sty["pt"].map(p_ix).tolist(),
        "colour": sty["colour"].map(c_ix).tolist(),
        "supplier": sty["Supplier"].map(clean_str).map(s_ix).tolist(),
        "pcol": sty["Primary Colour"].map(clean_str).map(pc_ix).tolist(),
        "suppliers": sup,
        "pcols": pcol,
        "scol": sty["Supplier Colour"].map(clean_str).map(sc_ix).tolist(),
        "scols": scol,
    }
    for key, col, money in STYLE_METRICS:
        styles[key] = to_int32(sty[col], money).tolist()
    # inbound units, when the export has them: stock in transit and stock on order
    for key, col in STYLE_INBOUND:
        if col in sty.columns:
            styles[key] = to_int32(pd.to_numeric(sty[col], errors="coerce").fillna(0), False).tolist()
    # weeks ranged (Newness tab): "# of wks ranged", matched loosely on its letters; -1 = blank
    wr_col = next((c for c in sty.columns if re.sub(r"[^a-z]", "", str(c).lower()).endswith(("wksranged", "weeksranged"))), None)
    if wr_col is not None:
        styles["wr"] = pd.to_numeric(sty[wr_col], errors="coerce").fillna(-1).round().astype(int).tolist()
    # replenishment indicator: the replen quintile (A-Replen ... E-Replen), else Replenishment Ind; best band first
    # matched loosely on the heading's letters ("Replenishment Ind", "Replenishment Ind ID", "Replen Ind",
    # "Replen-Quintile", "Replen-Quintile ID"); a trailing "ID" is dropped.
    # rq_over: a quintile per style row from elsewhere (the OOS style data), used in place of the style data's own
    norm = lambda c: re.sub(r"id$", "", re.sub(r"[^a-z]", "", str(c).lower()))
    q_col = next((c for c in sty.columns if norm(c).startswith("replen") and "quintile" in norm(c)), None)
    i_col = next((c for c in sty.columns if norm(c).startswith("replen") and norm(c).endswith(("ind", "indicator", "flag"))), None)
    def set_replen(rq_over=None):
        if q_col is None and i_col is None and rq_over is None:
            return
        blank = pd.Series("", index=sty.index)
        rq = rq_over if rq_over is not None else (sty[q_col] if q_col is not None else blank).map(lambda v: clean_str(v, ""))
        ri = (sty[i_col] if i_col is not None else blank).map(lambda v: clean_str(v, ""))
        # Replenishment / Y / Yes / True / 1 count as replenishment; "No Replenishment IND", N, blank don't
        is_rep = [bool(re.match(r"(?i)^(replen|r$|y$|yes$|true$|1$)", v)) for v in ri]
        qm = [re.match(r"(?i)^([A-E])(\b|-|\s|$)", v) for v in rq]
        lab = [m.group(1).upper() + "-Replen" if m else ("Replen (no quintile)" if r_ else "Non-replen") for m, r_ in zip(qm, is_rep)]
        reps = sorted(set(lab), key=lambda v: (v == "Non-replen", v == "Replen (no quintile)", v))
        r_ix = {v: i for i, v in enumerate(reps)}
        styles["reps"] = reps
        styles["rp"] = [r_ix[v] for v in lab]
        # Replen Ind on its own: Replenishment first, then not (from the quintile when there's no indicator column)
        styles["ris"] = ["Replenishment", "Non-replen"]
        styles["ri"] = [0 if (r_ if i_col is not None else m is not None) else 1 for m, r_ in zip(qm, is_rep)]
    print(f"replenishment: indicator {'from ' + repr(i_col) if i_col else 'not found'}; quintile {'from ' + repr(q_col) if q_col else 'not found'}")
    set_replen()

    # ---- Top 10 images (optional; needs SERPAPI_KEY) ------------------------
    from images import find_images
    tpc_of = {c["id"]: c["tpc"] for c in cgs}.get
    scol_of = dict(zip(codes_out, sty["Supplier Colour"].map(clean_str)))
    def query_of(st_):
        c = scol_of.get(st_, "")
        c = "" if c.lower() in ("", "(blank)", "no supplier colour") else c
        return f"Myer {st_} {c}".strip()
    styles["imgs"] = find_images(sty, tpc_of, query_of, args.image_cache, args.image_limit)

    # ---- MFP (Category report / WSSI) -----------------------------------
    mfp_meta, mfp_gz = None, b""
    if args.mfp and args.mfp_index:
        from mfp import build_mfp, read_calendar
        asat = args.mfp_asat
        if not asat and args.season and args.week:
            n_wk = re.search(r"\d+", args.week); season = args.season.split()[0].lower()
            for w in read_calendar(args.mfp_index):
                if n_wk and w["wk"] == int(n_wk.group()) and w["season"].lower() == season:
                    asat = w["code"]; break
        ov = pd.read_excel(args.mfp_bridge, engine="calamine") if args.mfp_bridge and pathlib.Path(args.mfp_bridge).exists() else None
        cgs, mfp_meta, mfp_raw, bridge_table, _u = build_mfp(args.mfp, args.mfp_index, cgs, asat, ov)
        mfp_gz = gzip.compress(mfp_raw, 9, mtime=0)
        if args.mfp_bridge_out:
            bridge_table.to_excel(args.mfp_bridge_out, index=False)
        print(f"mfp: {mfp_meta['n']:,} rows, as at {asat or 'not set'}, {(bridge_table['Bridged by'] != 'Class Group Index').sum()} class groups bridged outside the index")

    # ---- Aged health (class group level) -------------------------------------
    aged_h = None
    if args.aged:
        from mfp import read_aged
        cgs, aged_h, aged_bridge = read_aged(args.aged, cgs)
        if args.aged_bridge_out:
            aged_bridge.to_excel(args.aged_bridge_out, index=False)
        print(f"aged health: {len(aged_h['cg'])} class groups, {(aged_bridge['Bridged by'] != 'Class Group Index').sum()} bridged outside the index")

    # ---- ASR (automatic replenishment) ---------------------------------------
    promo = None
    if args.promo:
        from promo import read_promo
        promo, n_promo = read_promo(args.promo)
        print(f"promo: {n_promo:,} apparel offers ({', '.join(x['code'] for x in promo['seasons'])}; TY {promo['ty']}, LY {promo['ly']})")
    cs_gz = b""
    if args.cs:
        from cs import read_cs
        cgs, cs, n_cs = read_cs(args.cs, cgs)
        cs_gz = gzip.compress(json.dumps(cs, separators=(",", ":")).encode(), 9, mtime=0)
        print(f"customer spend: {n_cs:,} rows, {len(set(cs['d'])):,} days, as at day {cs['last']} (week {cs['wk']})")
    asr_gz = b""
    asr = None
    if args.asr:
        from mfp import read_asr
        cgs, asr, _a = read_asr(args.asr, cgs)
        m = re.search(r"\d+", args.week or "")
        asr["weeks"] = int(m.group()) if m else None  # weeks elapsed in the season, for STD run rates
        # Style bridge: a style can sit on several rows of the style data (colour / clearance cycle),
        # so sum them before matching to the ASR style codes.
        sb = sty.assign(_k=sty["_code"]).groupby("_k")[
            ["Sales Un HTD", "Sales Un HTD LY", "Avg Sales Un L4Wks", "SOH Un", "SOH Un Comp LY", "Sales Un", "Sales $"]].sum()
        # join key: the code itself when both files are at the same level; a style colour ASR export ("100997110 Blush")
        # against a style-level style export joins on the style number (its leading digits)
        by_style = styles["key"] == "Style" and any(not str(c).isdigit() for c in asr["styles"]["code"])
        jk = lambda c: (re.match(r"\s*(\d+)", str(c)).group(1) if re.match(r"\s*\d+", str(c)) else str(c)) if by_style else str(c)
        asr["styles"]["k"] = [jk(c) for c in asr["styles"]["code"]]
        asr["jk"] = "style" if by_style else "same"
        codes = pd.Index(asr["styles"]["k"])
        sb = sb.reindex(codes)
        asr["styles"]["m"] = sb["Sales Un HTD"].notna().astype(int).tolist()
        asr["styles"]["htd"] = sb["Sales Un HTD"].fillna(0).round().astype(int).tolist()
        asr["styles"]["l4"] = sb["Avg Sales Un L4Wks"].fillna(0).round(1).tolist()
        asr["styles"]["ssoh"] = sb["SOH Un"].fillna(0).round().astype(int).tolist()
        # for the style table: STD units LY, style SOH LY, and this week's sales units and $
        asr["styles"]["htdly"] = sb["Sales Un HTD LY"].fillna(0).round().astype(int).tolist()
        asr["styles"]["ssohly"] = sb["SOH Un Comp LY"].fillna(0).round().astype(int).tolist()
        asr["styles"]["wu"] = sb["Sales Un"].fillna(0).round().astype(int).tolist()
        asr["styles"]["ws"] = sb["Sales $"].fillna(0).round().astype(int).tolist()
        sup = sty.assign(_k=sty["_code"]).groupby("_k")["Supplier"].first().map(clean_str).reindex(codes).fillna("Unknown supplier")
        supl = sorted(set(sup))
        asr["suppliers"] = supl
        asr["styles"]["sup"] = [supl.index(s) for s in sup]
        # product type from the style data (the ASR extract has none); -1 = style not in the style data
        spt = sty.assign(_k=sty["_code"]).groupby("_k")["pt"].first().reindex(codes)
        pt_ix = {v: i for i, v in enumerate(pts)}
        asr["styles"]["pt"] = [pt_ix.get(v, -1) if isinstance(v, str) else -1 for v in spt]
        # store view by supplier too, so the ASR supplier filter applies to it: location x class group x quintile x supplier
        from mfp import ASR_COLS
        keys = [k for k, _ in ASR_COLS]
        s_sup = dict(zip(asr["styles"]["code"], asr["styles"]["sup"]))
        l_ix = {l: i for i, l in enumerate(asr["locs"]["id"])}
        lq = _a.assign(sp=_a["style"].map(s_sup)).groupby(["loc", "ci", "qi", "sp"])[keys].sum().reset_index()
        asr["lq"] = {"l": lq["loc"].map(l_ix).tolist(), "c": lq["ci"].astype(int).tolist(), "q": lq["qi"].tolist(), "p": lq["sp"].astype(int).tolist(),
                     **{k: (np.round(lq[k].to_numpy(), 1).tolist() if k in ("sohr", "f13") else lq[k].to_numpy().astype(int).tolist()) for k in keys}}
        print(f"asr: {len(asr['styles']['code']):,} styles, {len(asr['sq']['s']):,} style x quintile rows")
        # each style's quintile from the OOS style data: the quintile it holds in the most store sku-locations
        # (a style can sit in different quintiles by store), into the style data's replen quintile
        qa = _a[_a["q"].str.fullmatch(r"(?i)[A-E].*")].assign(k=lambda d: d["style"].map(jk))
        if len(qa):
            qa = qa.groupby(["k", "q"])["skuloc"].sum().reset_index().sort_values(["k", "skuloc", "q"], ascending=[True, False, True])
            q_of = qa.drop_duplicates("k").set_index("k")["q"]
            sk_ = sty["_code"].map(jk)
            set_replen(sk_.map(q_of).fillna("").astype(str))
            print(f"style quintile from the OOS style data: {int(sk_.isin(q_of.index).sum()):,} of {len(sty):,} style rows")

    # ---- OOS by location (overview of the ASR tab: in stock vs LY by region, store, category, supplier) ----
    if args.oos_loc:
        from mfp import read_oos_location
        cgs, ol = read_oos_location(args.oos_loc, cgs)
        if asr is None:  # the location file alone still fills the ASR overview
            asr = {"q": ol["q"], "styles": {"code": [], "desc": [], "cg": []}, "sq": {"s": [], "q": []}, "locs": {"id": [], "name": []},
                   "lq": {"l": [], "c": [], "q": []}, "weeks": None, "hasLoc": False}
        # one supplier list for the supplier filter: the style data's and this file's
        old = asr.get("suppliers") or []
        allsup = sorted(set(old) | set(ol["sups"]))
        six = {v: i for i, v in enumerate(allsup)}
        if old:
            asr["styles"]["sup"] = [six[old[i]] for i in asr["styles"]["sup"]]
            if "p" in asr["lq"]:
                asr["lq"]["p"] = [six[old[i]] for i in asr["lq"]["p"]]
        asr["suppliers"] = allsup
        ol["p"] = [six[ol["sups"][i]] for i in ol["p"]]
        # locations and brands against the dashboard's own lists (-1 = not in them)
        loc_ix = {l["id"]: i for i, l in enumerate(locs)}
        ol["lx"] = [loc_ix.get(l, -1) for l in ol["lid"]]
        bl = {b.lower(): i for i, b in enumerate(brands)}
        ol["bx"] = [bl.get(b.lower(), -1) for b in ol["brands"]]
        del ol["sups"]
        asr["ol"] = ol
        print(f"oos by location: {ol['n']:,} rows, {len(ol['lid'])} locations")
    if asr is not None:  # an ASR export with location ids but no names: name them from the store index and this file
        nm = {l["id"]: l["name"] for l in locs if l.get("name")}
        if "ol" in asr:
            nm.update({i: n for i, n in zip(asr["ol"]["lid"], asr["ol"]["lname"]) if n})
        asr["locs"]["name"] = [n or nm.get(i) or f"Location {i}" for i, n in zip(asr["locs"]["id"], asr["locs"]["name"])]
    if asr is not None:
        asr_gz = gzip.compress(json.dumps(asr, separators=(",", ":")).encode(), 9, mtime=0)

    meta = {
        "rfreq": upload_rules(),
        "built": dt.date.today().isoformat(),
        "season": args.season or "",
        "week": args.week or args.week_label or "",
        "n": n,
        "metrics": [k for k, _, _ in FACT_METRICS],
        "scale": [scale_of(m) for _, _, m in FACT_METRICS],
        "locs": locs, "cgs": cgs, "brands": brands, "pts": pts,
        "ncvs": [{"name": v, "colour": c_ix[ncv_colour(v)]} for v in ncvs],
        "colours": colours,
        "aged": aged,
        "mfp": mfp_meta,
        "agedh": aged_h,
        "promo": promo,
    }

    meta["nstyles"] = len(sty)
    meta["skey"] = styles["key"]  # "Style" or "Style colour": the page names its style columns after it
    meta_json = json.dumps(meta, separators=(",", ":"))
    style_gz = gzip.compress(pack_styles(styles), 9, mtime=0)
    fact_gz = gzip.compress(fact_raw, 9, mtime=0)
    password = args.password or os.environ.get("DASHBOARD_PASSWORD", "")
    template = (HERE / "template.html").read_text(encoding="utf-8")
    # --style-out: the style data (only the style tabs use it, about a third of the size) goes in its own file
    # next to the page, fetched when a style tab is first opened; the URL carries a hash so a cached copy never
    # pairs with the wrong page
    style_file = None
    if args.style_out:
        style_file, style_gz = style_gz, b""
    if password:  # encrypt everything; the page asks for the password before decoding
        parts = [meta_json.encode(), fact_gz, style_gz, mfp_gz, asr_gz, cs_gz]
        if style_file is not None:
            enc, style_file = encrypt_payload(password, parts, extra=style_file)
        else:
            enc = encrypt_payload(password, parts)
        template = (template.replace("/*__ENC__*/null", json.dumps(enc))
                    .replace("/*__META__*/null", "null").replace('"__FACT_B64__"', '""').replace('"__STYLE_B64__"', '""').replace('"__MFP_B64__"', '""').replace('"__ASR_B64__"', '""').replace('"__CS_B64__"', '""'))
    style_url = "null"
    if style_file is not None:
        import hashlib
        out_style = pathlib.Path(args.style_out)
        out_style.write_bytes(style_file)
        style_url = json.dumps(f"{out_style.name}?v={hashlib.sha256(style_file).hexdigest()[:12]}")
        print(f"wrote {out_style}: {len(style_file)/1e6:.1f} MB of style data, loaded when a style tab opens")
    html = (template
            .replace("/*__STYLE_URL__*/null", style_url)
            .replace("/*__ENC__*/null", "null")
            .replace("/*__META__*/null", meta_json.replace("</", "<\\/"))
            .replace("__FACT_B64__", base64.b64encode(fact_gz).decode("ascii"))
            .replace("__LOGO_DARK__", data_uri(HERE / "assets" / "myer-logo-dark.png"))
            .replace("__LOGO_LIGHT__", data_uri(HERE / "assets" / "myer-logo-light.png"))
            .replace("__STYLE_B64__", base64.b64encode(style_gz).decode("ascii"))
            .replace("__MFP_B64__", base64.b64encode(mfp_gz).decode("ascii"))
            .replace("__ASR_B64__", base64.b64encode(asr_gz).decode("ascii"))
            .replace("__CS_B64__", base64.b64encode(cs_gz).decode("ascii")))
    if not args.artifact:  # standalone file: full document so browsers use standards mode
        html = "<!doctype html>\n<html lang=\"en\">\n" + html + "\n</html>\n"
    pathlib.Path(args.out).write_text(html, encoding="utf-8")
    print(f"wrote {args.out}: {len(html)/1e6:.1f} MB, {n:,} location rows, {len(sty):,} style rows")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--location", required=True)
    ap.add_argument("--style", required=True)
    ap.add_argument("--class-index", required=True)
    ap.add_argument("--store-index", required=True)
    ap.add_argument("--out", default="weekly_dashboard.html")
    ap.add_argument("--season", default="", help='e.g. "Summer 26"; shown in the header')
    ap.add_argument("--week", default="", help='e.g. "Week 6"; shown in the header')
    ap.add_argument("--week-label", default="", help=argparse.SUPPRESS)
    ap.add_argument("--style-out", default="", help="write the style data to this file (next to --out) and load it on demand")
    ap.add_argument("--password", default="", help="encrypt the data behind a password (or set DASHBOARD_PASSWORD); never commit it")
    ap.add_argument("--image-cache", default="", help="JSON cache of Top 10 image look-ups (SerpApi)")
    ap.add_argument("--image-limit", type=int, default=30, help="max new SerpApi look-ups per build")
    ap.add_argument("--mfp", default="", help="MFP Upload workbook (Category report and WSSI)")
    ap.add_argument("--mfp-index", default="", help="MFP index workbook (calendar)")
    ap.add_argument("--mfp-asat", default="", help='as-at week code, e.g. "SH27 Wk18" (default: from --season/--week)')
    ap.add_argument("--mfp-bridge", default="", help="optional override workbook for MFP class group bridging")
    ap.add_argument("--mfp-bridge-out", default="", help="write the class group bridge used to this .xlsx")
    ap.add_argument("--aged", default="", help="Aged Health workbook (class group level)")
    ap.add_argument("--aged-bridge-out", default="", help="write the aged health class group bridge to this .xlsx")
    ap.add_argument("--oos-loc", default="", help="MYER OOS LOCATION: OOS by location, class group, supplier, brand and quintile, TY and LY")
    ap.add_argument("--promo", default="", help="Promotional activity sheet (offers by season and week)")
    ap.add_argument("--cs", default="", help="Customer Spend Report (day x class group: customer spend, B&M, online)")
    ap.add_argument("--asr", default="", help="ASR / OOS workbook (style x location x quintile)")
    ap.add_argument("--artifact", action="store_true", help="omit the doctype wrapper (for claude.ai Artifact publishing)")
    build(ap.parse_args())
