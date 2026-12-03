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
      --out weekly_dashboard.html [--week-label "Week 18"]
"""
import argparse
import base64
import datetime as dt
import gzip
import json
import pathlib

import numpy as np
import pandas as pd

HERE = pathlib.Path(__file__).resolve().parent
NO_COLOUR = "No NCV"

# Metric order inside the binary fact table. $ values are stored in cents.
FACT_METRICS = [
    ("su", "Sales Un", False),
    ("su_ly", "Sales Un Comp LY", False),
    ("s", "Sales $", True),
    ("s_ly", "Sales $ Comp LY", True),
    ("sh", "Sales $ HTD", True),
    ("sh_ly", "Sales $ HTD LY", True),
    ("md", "MD $", True),
    ("mdh", "MD $ HTD", True),
    ("gp", "2nd GP $", True),
    ("gp_ly", "2nd GP $ Comp LY", True),
    ("sohu", "SOH Un", False),
    ("sohu_ly", "SOH Un Comp LY", False),
    # stock values are stored in whole dollars (cents add size, not insight)
    ("wac", "SOH WAC $", "dollars"),
    ("wac_ly", "SOH WAC $ Comp LY", "dollars"),
    ("sohr", "SOH $", "dollars"),  # allocated from style file, see allocate_soh_retail
    ("sohr_ly", "SOH $ Comp LY", "dollars"),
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
    ("wac", "SOH WAC $", True),
    ("sohr", "SOH $", True),
]


def read_extract(path):
    df = pd.read_excel(path, header=2, engine="calamine")
    return df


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


def allocate_soh_retail(loc, sty):
    """SOH $ (retail) only exists in the style extract. Spread it onto location
    rows by SOH cost share within class group x brand x product type x NCV colour
    (falls back to SOH unit share, then an even split). Totals at that grain match
    the style extract exactly; the split by location / NCV month is an estimate."""
    key = ["cg", "brand", "pt", "colour"]
    s = sty.groupby(key)[["SOH $", "SOH $ Comp LY"]].sum()
    for ty, (ret, wac, un) in {
        "SOH $": ("SOH $", "SOH WAC $", "SOH Un"),
        "SOH $ Comp LY": ("SOH $ Comp LY", "SOH WAC $ Comp LY", "SOH Un Comp LY"),
    }.items():
        g = loc.groupby(key)
        wac_tot = g[wac].transform("sum")
        un_tot = g[un].transform("sum")
        cnt = g[wac].transform("size")
        share = np.where(
            wac_tot.abs() > 1e-9,
            loc[wac] / wac_tot.replace(0, np.nan),
            np.where(un_tot.abs() > 0, loc[un] / un_tot.replace(0, np.nan), 1.0 / cnt),
        )
        target = loc[key].merge(s[[ret]], left_on=key, right_index=True, how="left")[ret].fillna(0).to_numpy()
        loc[ty] = np.nan_to_num(share) * target
    return loc


def scale_of(money):
    return 100 if money is True else 1


def to_int32(series, money):
    vals = series.to_numpy(dtype="float64")
    vals = np.round(vals * scale_of(money))
    if np.abs(vals).max(initial=0) >= 2**31:
        raise ValueError(f"value overflow in {series.name}")
    return vals.astype("<i4")


def b64gz(raw: bytes) -> str:
    return base64.b64encode(gzip.compress(raw, 9)).decode("ascii")


def build(args):
    loc = read_extract(args.location)
    sty = read_extract(args.style)
    sty.columns = ["CG ID", "CG DESC", "Brand", "Supplier ID", "Supplier", "Clearance Cycle",
                   "Style", "Style DESC"] + list(sty.columns[8:])
    cgi = pd.read_excel(args.class_index, engine="calamine")
    sti = pd.read_excel(args.store_index, engine="calamine")

    # ---- dimensions -------------------------------------------------------
    loc = loc.rename(columns={"Location ID": "loc", "Class Group ID": "cg", "Brand ID": "brand",
                              "Product Type ID": "pt", "NCV ID": "ncv"})
    loc["brand"] = loc["brand"].map(clean_str)
    loc["pt"] = loc["pt"].map(clean_str)
    loc["ncv"] = loc["ncv"].map(lambda v: clean_str(v, "No NCV"))
    loc["colour"] = loc["ncv"].map(ncv_colour)

    sty = sty.rename(columns={"CG ID": "cg", "Product Type": "pt"})
    sty["brand"] = sty["Brand"].map(clean_str)
    sty["pt"] = sty["pt"].map(clean_str)
    sty["colour"] = sty["Clearance Cycle"].map(
        lambda v: NO_COLOUR if clean_str(v) in ("No Clearance Cycle Label", "(blank)") else clean_str(v).title())

    loc = allocate_soh_retail(loc, sty)

    # class groups (merch hierarchy from the Class Group Index)
    cgi.columns = ["id", "desc", "tpc_id", "tpc", "cat_id", "cat", "mcat_id", "mcat", "mix"]
    cg_ids = sorted(set(cgi["id"]) | set(loc["cg"]) | set(sty["cg"]))
    cgi = cgi.set_index("id")
    cg_desc_fallback = dict(zip(loc["cg"], loc["Class Group DESC"]))
    cgs = []
    for cid in cg_ids:
        if cid in cgi.index:
            r = cgi.loc[cid]
            cgs.append({"id": int(cid), "desc": clean_str(r["desc"]),
                        "tpc": f'{clean_str(r["tpc_id"])} {clean_str(r["tpc"])}',
                        "mcat": clean_str(r["mcat"]), "cat": clean_str(r["cat"]),
                        "mix": clean_str(r["mix"])})
        else:
            cgs.append({"id": int(cid), "desc": clean_str(cg_desc_fallback.get(cid)),
                        "tpc": "Unmapped", "mcat": "Unmapped", "cat": "Unmapped", "mix": "Unmapped"})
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
    # metrics: int32, byte-shuffled (all low bytes, then next bytes...) for compression
    parts += [to_int32(loc[c], money).view(np.uint8).reshape(-1, 4).T.copy() for _, c, money in FACT_METRICS]
    fact_raw = b"".join(p.tobytes() for p in parts)

    # ---- styles (Top 100 page) -------------------------------------------
    sty["Sales Un HTD"] = sty["Sales Un HTD"]
    keep = sty[["Sales Un", "Sales $", "Sales $ HTD", "2nd GP $", "Sales Un HTD"]].abs().sum(axis=1) > 0
    sty = sty[keep].reset_index(drop=True)
    sup = sorted(set(sty["Supplier"].map(clean_str)))
    s_ix = {v: i for i, v in enumerate(sup)}
    pcol = sorted(set(sty["Primary Colour"].map(clean_str)))
    pc_ix = {v: i for i, v in enumerate(pcol)}
    styles = {
        "n": len(sty),
        "style": sty["Style"].astype("int64").tolist(),
        "desc": sty["Style DESC"].map(clean_str).tolist(),
        "cg": sty["cg"].map(cg_index).tolist(),
        "brand": sty["brand"].map(b_ix).tolist(),
        "pt": sty["pt"].map(p_ix).tolist(),
        "colour": sty["colour"].map(c_ix).tolist(),
        "supplier": sty["Supplier"].map(clean_str).map(s_ix).tolist(),
        "pcol": sty["Primary Colour"].map(clean_str).map(pc_ix).tolist(),
        "suppliers": sup,
        "pcols": pcol,
    }
    for key, col, money in STYLE_METRICS:
        styles[key] = to_int32(sty[col], money).tolist()

    meta = {
        "built": dt.date.today().isoformat(),
        "weekLabel": args.week_label or "",
        "n": n,
        "metrics": [k for k, _, _ in FACT_METRICS],
        "scale": [scale_of(m) for _, _, m in FACT_METRICS],
        "locs": locs, "cgs": cgs, "brands": brands, "pts": pts,
        "ncvs": [{"name": v, "colour": c_ix[ncv_colour(v)]} for v in ncvs],
        "colours": colours,
    }

    template = (HERE / "template.html").read_text(encoding="utf-8")
    html = (template
            .replace("/*__META__*/null", json.dumps(meta, separators=(",", ":")).replace("</", "<\\/"))
            .replace("__FACT_B64__", b64gz(fact_raw))
            .replace("__STYLE_B64__", b64gz(json.dumps(styles, separators=(",", ":")).encode())))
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
    ap.add_argument("--week-label", default="")
    ap.add_argument("--artifact", action="store_true", help="omit the doctype wrapper (for claude.ai Artifact publishing)")
    build(ap.parse_args())
