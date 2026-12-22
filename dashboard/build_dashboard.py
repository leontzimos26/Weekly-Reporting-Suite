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

try:
    from books import read_excel, paths_of
except ImportError:  # imported as dashboard.build_dashboard (tests)
    from dashboard.books import read_excel, paths_of

HERE = pathlib.Path(__file__).resolve().parent
NO_COLOUR = "No clearance cycle"  # the full price "colour"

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


def header_row(path, must, scan=6, default=0):
    """The 0-based row holding the headings: the first of the top rows with every heading in must (compared on
    letters and digits). The BigQuery views put the headings on row 1; the older cube exports have title rows
    above them (row 3 for the location and style extracts, row 2 for MFP and aged health)."""
    top = read_excel(path, header=None, nrows=scan)
    norm = lambda v: re.sub(r"[^a-z0-9]", "", str(v).lower()) if not pd.isna(v) else ""
    want = [norm(m) for m in must]
    for i in range(len(top)):
        row = {norm(v) for v in top.iloc[i]}
        if all(w in row for w in want):
            return i
    return default


def read_extract(path, must=("Location ID", "Class Group ID")):
    """Location extract: headings on row 1 (BigQuery view) or row 3 (cube export with a title row)."""
    return read_excel(path, header=header_row(path, must, default=2))


def style_key_label(heading):
    """The 7th column of the style export is Style, or Style Colour (or SKU: Cosmetics, Hardgoods and Marketplace &
    Services are by SKU) once the export is at style colour level. The page names the column by GM Department."""
    return "Style colour" if re.sub(r"[^a-z]", "", str(heading).lower()).startswith(("stylecol", "stylecolor")) or re.sub(r"[^a-z]", "", str(heading).lower()) in ("sku", "skuid", "skucode") else "Style"


def join_blank(a, b):
    """a, with its blank cells filled from b (one key or description column out of two, row by row)."""
    blank = a.isna() | (a.astype(str).str.strip() == "")
    return a.where(~blank, b)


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


# Style extract headings read by name (BigQuery view layout): target -> headings it may go by, first found wins
STYLE_NAMED = [("cg", ("Class Group ID", "Class Group")), ("Brand", ("Brand", "Brand ID", "Brand DESC")),
               ("Supplier", ("Supplier", "Supplier DESC", "Supplier Name")),
               ("Clearance Cycle", ("Clearance Cycle", "Clearance Cycle Label", "Clearance Cycle Label ID", "Clearance Cycle ID")),
               ("Style", ("Style Colour", "Style Color", "SKU", "Style Colour / SKU", "Style", "Style Colour ID", "Style Color ID", "SKU ID", "Style ID")),
               ("Style DESC", ("Style Colour description", "Style Colour DESC", "Style Color description", "SKU description", "SKU DESC",
                               "Style Colour / SKU description", "Style description", "Style DESC"))]


def read_style_extract(path):
    """Style (or style colour) extract, national. Two layouts:
    - BigQuery view: headings on row 1, every column read by name (Class Group ID, Brand, Supplier, Clearance Cycle,
      Style Colour, Style Colour description, Product Type, ...); no class group name or supplier ID.
    - Cube export: a title row, a blank row, then headings, with the first eight columns by position (code then an
      unheaded description for class group, supplier and style)."""
    hr = header_row(path, ["Product Type"], default=-1)
    if hr < 0:
        hr = header_row(path, ["Product Type ID"], default=-1)
    if hr < 0:  # no product type column: find the headings by brand and supplier instead
        hr = header_row(path, ["Brand", "Supplier"], default=2)
    sty = read_excel(path, header=hr)
    cols = [str(c).strip() for c in sty.columns]
    sty.columns = cols
    unnamed = lambda c: str(c).startswith("Unnamed")
    # cube export (headings on row 3, whether its description columns have headings or not): positional, as before
    if len(cols) > 7 and (hr >= 2 or unnamed(cols[1])):
        key_label = style_key_label(cols[6])
        sty.columns = ["cg", "CG DESC", "Brand", "Supplier ID", "Supplier", "Clearance Cycle",
                       "Style", "Style DESC"] + cols[8:]
    else:
        low = {c.lower(): c for c in cols}
        ren, key_label = {}, "Style"
        for target, names in STYLE_NAMED:
            src = next((low[n.lower()] for n in names if n.lower() in low and low[n.lower()] not in ren), None)
            if src is None and target == "Style DESC" and "Style" in ren.values():
                # the description in an unheaded column right after the code
                i = cols.index(next(k for k, v in ren.items() if v == "Style")) + 1
                src = cols[i] if i < len(cols) and unnamed(cols[i]) else None
            if src is None:
                if target in ("cg", "Style"):
                    raise SystemExit(f"STYLE INFO: no {' / '.join(names)} column")
                continue
            ren[src] = target
            if target == "Style":
                key_label = style_key_label(src)
        sty = sty.rename(columns=ren)
        # SKU joins to Style Colour (and SKU description to Style Colour description): one file can key some rows on
        # style colour (Apparel) and others on SKU (Cosmetics, Hardgoods, ...), each row filled in one or the other
        for target, names in STYLE_NAMED:
            if target in ("Style", "Style DESC") and target in sty.columns:
                for n in names:
                    if n.lower().startswith("style ") and "col" not in n.lower() or n == "Style":
                        continue  # a style-level column never fills a style colour / SKU row
                    src = low.get(n.lower())
                    if src is not None and src not in ren and src in sty.columns:
                        sty[target] = join_blank(sty[target], sty[src])
        for c in ("Brand", "Supplier", "Clearance Cycle", "Style DESC"):
            if c not in sty.columns:
                sty[c] = ""
        sty["cg"] = pd.to_numeric(sty["cg"], errors="coerce")
        if sty["cg"].isna().any():
            print(f"WARNING: STYLE INFO: {int(sty['cg'].isna().sum()):,} rows with no numeric Class Group ID skipped")
        sty = sty[sty["cg"].notna()].copy()
        sty["cg"] = sty["cg"].astype("int64")
    sty.attrs["key_label"] = key_label
    # Product Type, Primary Colour and Supplier Colour: the heading itself, its ID column, or the same in other
    # capitals / spacing or with Desc / Description / Name after it. A file without one still builds, as (blank).
    classifications = {"Product Type": "pt", "Primary Colour": "Primary Colour", "Supplier Colour": "Supplier Colour"}
    squash = lambda h: re.sub(r"[^a-z0-9]", "", str(h).lower()).replace("color", "colour")
    heads = {}
    for c in sty.columns:
        heads.setdefault(squash(c), c)
    ren = {}
    for name, target in classifications.items():
        k = squash(name)
        src = next((heads[h] for h in (k, k + "id", k + "desc", k + "description", k + "name") if h in heads), None)
        if src is None:
            print(f"WARNING: STYLE INFO: no '{name}' column; it shows as (blank)")
            sty[target] = ""
        elif src != target:
            ren[src] = target
    return sty.rename(columns=ren)


def cycle_colour(label):
    """Full price or the clearance colour of a cycle (the location upload's Clearance Cycle column, and the style
    data's): "No Clearance Cycle" (or "No Clearance Cycle Label") is full price; every other cycle is clearance,
    named by its colour ("Orange", or the part after the dash of "NCV OCT 2026-Orange"). A blank cycle is clearance
    too, as "(blank)". The older NCV ID column keeps its own reading (ncv_colour: "No NCV" = full price)."""
    s = clean_str(label, "")
    if not s:
        return "(blank)"
    if s.lower().startswith(("no clearance", "no ncv")):
        return NO_COLOUR
    return ncv_colour(s) if "-" in s else s.title()


# the Newness tab's weeks ranged column, right after Replenishment Ind (read by name, loosely, so older headings still work)
WEEKS_RANGED = "# Weeks Ranged|# of wks ranged|# Wks Ranged"

# headings the location upload's cycle column may have, first found wins: Clearance Cycle replaces NCV ID
CYCLE_COLS = ("NCV ID", "Clearance Cycle", "Clearance Cycle Label", "Clearance Cycle ID", "Clearance Cycle Label ID", "NCV")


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


# Class Group Index headings (letters only) for id, desc, tpc_id, tpc, cat_id, cat, mcat_id, mcat, mix
CLASS_INDEX_HEADINGS = [("classgroupid", "classgroup", "classgroupcode"), ("classgroupdesc", "classgroupname", "classgroupdescription"),
                        ("planningtpcid", "tpcid", "tpc"), ("planningtpcdesc", "tpcdesc", "tpcname", "planningtpcname"),
                        ("planningcategoryid", "categoryid"), ("planningcategorydesc", "categorydesc", "category", "categoryname"),
                        ("planningmajorcategoryid", "majorcategoryid"), ("planningmajorcategorydesc", "majorcategorydesc", "majorcategory", "majorcategoryname"),
                        ("merchandisemixid", "merchandisemix", "merchandisemixdesc", "mix")]


def class_index(cgi):
    """The Class Group Index, one row per class group code (index: the code as an int).

    The code is the key everywhere; names and the hierarchy only ever come from here, so a renamed class group
    just shows its new name. The first nine columns are positional; Remit is optional and found by its heading,
    so files without it still build (every class group is then "Unmapped" for Remit). Rows without a numeric
    code (blank rows, a Total row) are skipped, a code saved as text ("1234") counts as 1234, and a code listed
    twice keeps its first row."""
    def named(*names):
        col = next((c for c in cgi.columns if re.sub(r"[^a-z]", "", str(c).lower()) in names), None)
        return cgi[col] if col is not None else pd.Series([None] * len(cgi), index=cgi.index)
    remit, gmd = named("remit"), named("gmdepartment", "gmdepartments", "gmdept", "gmdepartmentdesc")
    # the nine hierarchy columns by heading when every one is recognised (so a moved column still maps), else by position
    heads = [re.sub(r"[^a-z]", "", str(c).lower()) for c in cgi.columns]
    pick = [next((i for i, h in enumerate(heads) if h in names), None) for names in CLASS_INDEX_HEADINGS]
    if all(i is not None for i in pick) and len(set(pick)) == len(pick):
        cgi = cgi.iloc[:, pick].copy()
    else:
        cgi = cgi.iloc[:, :9].copy()
    cgi.columns = ["id", "desc", "tpc_id", "tpc", "cat_id", "cat", "mcat_id", "mcat", "mix"]
    cgi["remit"] = remit.to_numpy()
    cgi["gmd"] = gmd.to_numpy()
    ids = pd.to_numeric(cgi["id"].map(lambda v: str(v).strip() if isinstance(v, str) else v), errors="coerce")
    keep = ids.notna() & (ids == ids.round())
    cgi = cgi[keep].assign(id=ids[keep].astype("int64"))
    dup = sorted(set(cgi.loc[cgi["id"].duplicated(), "id"]))
    if dup:
        print(f"class group index: {len(dup)} code{'s' if len(dup) > 1 else ''} listed more than once, first row used: "
              f"{', '.join(map(str, dup[:10]))}{' ...' if len(dup) > 10 else ''}")
    return cgi.drop_duplicates("id").set_index("id")


# GM Departments: the level above TPC. A "GM Department" column in the Class Group Index wins; otherwise the
# department comes from the class group's TPC code. TPCs not listed here show as "Unmapped".
GM_DEPARTMENTS = {
    "B15": "Cosmetics",
    "B20": "Apparel", "B25": "Apparel", "B30": "Apparel", "B40": "Apparel", "B45": "Apparel",
    "B50": "Hardgoods", "B55": "Hardgoods",
    "B75": "Marketplace & Services", "B76": "Marketplace & Services", "B77": "Marketplace & Services",
    "B78": "Marketplace & Services",
}
GM_ORDER = ["Cosmetics", "Apparel", "Hardgoods", "Marketplace & Services"]


def gm_department(tpc, explicit=None):
    """GM Department of a class group from its TPC ("B15 Cosmetics", "B40 - Menswear" or "B40"), unless the index gives one."""
    given = clean_str(explicit, "")
    if given and given.lower() != "unmapped":
        return given
    m = re.match(r"\s*([A-Z]\d{2})", str(tpc or ""))
    return GM_DEPARTMENTS.get(m.group(1), "Unmapped") if m else "Unmapped"


def store_index(sti):
    """Store Index -> id, name, type, region_id, region, cluster, fulfil, dj. Two layouts: the current file (ten
    columns, with a second Location / Location Name pair in columns 7 and 8 that isn't read) and the plan's
    eight columns (Location ID, Location name, Store type, Region ID, Region, Store cluster, Fulfilment type,
    David Jones index)."""
    norm = lambda c: re.sub(r"[^a-z]", "", str(c).lower())
    heads = [norm(c) for c in sti.columns]
    # by heading when every column is recognised (a moved or added column then still maps); else by position
    at = lambda *names: next((i for i, h in enumerate(heads) if h in names), None)
    rid, rname = at("regionid"), at("regionname")
    by_name = [at("locationid", "location", "locationcode"), at("locationname", "locationdesc", "locationdescription"),
               at("storetype", "locationtype"), rid if rid is not None else (at("region") if rname is not None else None),
               rname if rname is not None else at("region"), at("storecluster", "cluster"),
               at("fulfilmenttype", "fulfilemnttype", "fulfillmenttype", "fulfilment"), at("davidjonesindex", "davidjones", "djindex", "djs")]
    old = len(heads) >= 10 and heads[6].startswith("location")
    if all(i is not None for i in by_name) and len(set(by_name)) == len(by_name):
        sti = sti.iloc[:, by_name].copy()
    else:
        sti = sti.iloc[:, :6].join(sti.iloc[:, 8:10]) if old else sti.iloc[:, :8].copy()
    sti.columns = ["id", "name", "type", "region_id", "region", "cluster", "fulfil", "dj"]
    ids = pd.to_numeric(sti["id"], errors="coerce")
    return sti[ids.notna()].assign(id=ids[ids.notna()].astype("int64"))


def scale_of(money):
    return 100 if money is True else 1


def zigzag_planes(a):
    """int32 -> zigzag (small negatives stay small), then byte planes (all low bytes, then the next...): gzips far tighter."""
    a = np.asarray(a, dtype="<i4")
    z = ((a << 1) ^ (a >> 31)).view("<u4")
    return z.view(np.uint8).reshape(-1, 4).T.copy()

STYLE_INBOUND = [("sit", "SIT Un"), ("soa", "SOA Un"), ("soo", "SOO Un")]  # optional columns of the style export


def style_inbound(sty):
    """Inbound units from the style export, each optional, headings matched on letters and digits only:
    sit (SIT Un), soo (SOO Un), and sia, stock in transit plus allocated: a "SIT Un + SOA Un" column when the export
    has one, else SIT Un + SOA Un added up from their own columns. {key: numbers}, only for what the export has."""
    by = {letters(c): c for c in sty.columns}
    col = lambda name: num(sty[by[letters(name)]]) if letters(name) in by else None
    out = {k: v for k, v in ((k, col(c)) for k, c in STYLE_INBOUND) if v is not None}
    both = next((c for h, c in by.items() if re.fullmatch(r"sit(un)?(and)?soa(un)?", h)), None)
    if both is not None:
        out["sia"] = num(sty[both])
    elif "sit" in out or "soa" in out:
        out["sia"] = out.get("sit", 0) + out.get("soa", 0)
    out.pop("soa", None)
    return out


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


def num(series):
    """A measure column as numbers: blank or unreadable cells are 0 (a BigQuery view leaves a blank where the cube
    export put 0), text numbers with thousands commas count."""
    if series.dtype == object:
        series = series.map(lambda v: v.replace(",", "").strip() if isinstance(v, str) else v)
    return pd.to_numeric(series, errors="coerce").fillna(0.0)


def letters(c):
    return re.sub(r"[^a-z0-9]", "", str(c).lower())


def canon_columns(df, names):
    """Rename headings that match one of names on letters and digits only ("Class group ID", "Sales $ ") to that name."""
    want = {letters(n): n for n in names}
    ren = {c: want[letters(c)] for c in df.columns if letters(c) in want and c != want[letters(c)] and want[letters(c)] not in df.columns}
    return df.rename(columns=ren)


def to_int32(series, money):
    vals = num(series).to_numpy(dtype="float64")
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
    opt = optional headings [heading, expected after, what waits on it]: missing ones only warn.
    alt = layouts the build accepts, newest (the BigQuery view) first: the page checks the file against the first
    one whose headings it finds, else reports against the first."""
    from mfp import MEASURES, OPTIONAL, ASR_COLS, AGED_COLS
    why = {"Sls U": "sales units are left off the WSSI and Category report.", "CSOH U": "closing stock units are left off the WSSI and Category report.",
           "Sls C": "sales at cost is worked out as sales - (2nd GP - deals) instead."}
    mfp_opt = [[c, None, next(t for k, t in why.items() if c.endswith(k))] for _, c, _k in OPTIONAL]
    loc_cols = ["Location ID", "Class Group ID", "Brand ID", "Product Type ID", "Clearance Cycle|Clearance Cycle Label ID|Clearance Cycle Label|Clearance Cycle ID|NCV ID"] + [c for _, c, _ in FACT_METRICS]
    sty_cols = [c for _, c, _ in STYLE_METRICS]
    from mfp import OL_COLS
    cycle = "Clearance Cycle|Clearance Cycle Label ID|Clearance Cycle Label|Clearance Cycle ID"
    sc = [["Style Colour|SKU", "Clearance Cycle", "the style pages key on style colour (or SKU); a Style column still builds, at style level."],
          ["Style Colour description|SKU description|Style description", None, "the style tables show codes only (descriptions fill in from the ASR file where it has them)."],
          ["Replen-Quintile|Replen-Quintile ID", None, "the replenishment filter falls back to the ASR quintiles or Replenishment Ind."],
          ["Replenishment Ind|Replenishment Ind ID", None, "replenishment comes from the quintile alone."],
          [WEEKS_RANGED, "Replenishment Ind|Replenishment Ind ID", "the Newness tab (styles ranged 1-4 or 1-8 weeks) stays empty."]]
    ol_cols = [c for _, c in OL_COLS if c != "Aged SOH WAC $ (>=26Wks)"]
    ol_opt = [["Location ID|Region|Region DESC|Region Name|Region ID", None, "without it the file is national (no region views)."],
              ["Brand ID", None, "the OOS views can't be cut by brand."],
              ["Aged SOH WAC $ (>=26Wks)", None, "aged stock on the OOS views shows as zero."]]
    return {
        "location": {"alt": [{"row": 1, "cols": loc_cols, "ids": ["Location ID", "Class Group ID"]},
                             {"row": 3, "cols": loc_cols, "ids": ["Location ID", "Class Group ID"]}]},
        "style": {"alt": [{"row": 1, "cols": ["Class Group ID|Class Group", "Style Colour|SKU|Style", "Brand", "Supplier", cycle, "Product Type|Product Type ID",
                                              "Primary Colour|Primary Colour ID", "Supplier Colour|Supplier Colour ID", "Avg Sales Un L4Wks"] + sty_cols, "opt": sc},
                          {"row": 3, "min": 8, "cols": ["Product Type|Product Type ID", "Primary Colour|Primary Colour ID",
                                                        "Supplier Colour|Supplier Colour ID", "Avg Sales Un L4Wks"] + sty_cols, "opt": sc[-1:]}]},
        "mfp": {"alt": [{"row": 1, "cols": ["Week", "Class Group ID", "Regular or clearance"] + [c for _, c, _ in MEASURES], "opt": mfp_opt},
                        {"row": 2, "cols": [c for _, c, _ in MEASURES], "opt": mfp_opt}]},
        "aged": {"alt": [{"row": 1, "cols": [c for _, c in AGED_COLS]}, {"row": 2, "min": 17}]},
        # ASR Sku list detail: one row per SKU, national; the older ASR OOS extract (style x location x quintile) still builds
        "asr": {"alt": [{"row": 1, "cols": ["Style Colour", "SKU", "Quintile SHORT_DESC|Quintile", "Class Group"] + [c for _, c in ASR_COLS],
                         "opt": [["SKU DESC", None, "SKUs that aren't in the style data show their code only."],
                                 ["Supplier", None, "SKUs that aren't in the style data show as Unknown supplier."]]},
                        {"row": 1, "prefix": 14, "cols": ["Style|Style Colour|SKU", "Quintile|Quintile SHORT_DESC", "Class Group"] + [c for _, c in ASR_COLS],
                         "opt": [["Style Colour|SKU", None, "the ASR style views key on style colour (or SKU); a Style column still builds, at style level."],
                                 ["Location", None, "without it the ASR file is national, so the store views come from the OOS location file only."]]}]},
        # the BigQuery view: one heading row; the OOS Data cube export: group headings on row 1, the measures on row 2
        "oos_loc": {"alt": [{"row": 1, "cols": ["Class Group ID", "Supplier DESC", "Quintile SHORT_DESC|Quintile"] + ol_cols, "opt": ol_opt},
                            {"row": 2, "cols": ol_cols, "opt": ol_opt[2:]}]},
        "promo": {"row": 1, "cols": ["Season", "Week", "Campaign", "OFFER name", "tpc_name", "business_name", "start_date", "end_date",
                                     "Offer status", "online", "store_availability"],
                  "opt": [["Event Description", "Campaign", "the calendar shows one event per campaign, and Brands We Love offers aren't flagged."],
                          ["perc_est_sales_mix_offer_to_event", None, "the offers' share of event sales shows as zero."]]},
        "cs": {"row": 1, "cols": ["Day", "Class Group", "Week", "Customer Spend $", "Customer Spend $ POS|B&M", "Customer Spend $ ORDERS|Online Spend"], "ids": ["Class Group"],
               "opt": [["Parent Brand", None, "the Consumer Spend Merchandise view's Brand level stays off until the export has it."],
                       ["Sales $", None, "the Consumer Spend page leaves out its Sales $ columns until the export has it."]]},
        "class_index": {"row": 1, "min": 9, "ids": 0},
        "store_index": {"row": 1, "min": 8, "ids": 0},
        "mfp_index": {"row": 2, "min": 5, "sheet": "Sheet1"},
    }


LOC_IDS = ["Location ID", "Class Group ID", "Brand ID", "Product Type ID"]


def clean_location(loc, mcols):
    """The location extract with its headings matched loosely (capitals and spaces don't matter), measures as numbers
    (blank = 0) and whole-number location and class group IDs. A row with figures but no location or class group ID
    stops the build with a clear message rather than being dropped or misplaced; empty rows are dropped."""
    loc = canon_columns(loc, LOC_IDS + mcols + ["Location DESC", "Class Group DESC"])
    miss = [c for c in LOC_IDS + mcols if c not in loc.columns]
    if miss:
        raise SystemExit(f"LOCATION INFO: missing column{'s' if len(miss) > 1 else ''} {', '.join(miss)}.")
    for c in mcols:
        loc[c] = num(loc[c])
    for c in ("Location ID", "Class Group ID"):
        loc[c] = pd.to_numeric(loc[c], errors="coerce")
    bad = loc["Location ID"].isna() | loc["Class Group ID"].isna() | (loc["Location ID"] % 1 != 0) | (loc["Class Group ID"] % 1 != 0)
    has = loc[mcols].abs().sum(axis=1) > 0
    if (bad & has).any():
        n, sales = int((bad & has).sum()), loc.loc[bad & has, "Sales $"].sum()
        raise SystemExit(f"LOCATION INFO: {n:,} row{'s' if n > 1 else ''} with figures (Sales $ {sales:,.0f}) "
                         "have a blank or non-numeric Location ID or Class Group ID. Fix the export and upload it again.")
    loc = loc[~bad].copy()
    loc["Location ID"] = loc["Location ID"].astype("int64")
    loc["Class Group ID"] = loc["Class Group ID"].astype("int64")
    return loc


def build(args):
    loc = read_extract(args.location)
    sty = read_style_extract(args.style)
    # the index files are optional: without one, class groups / locations show as Unmapped (names from the extract)
    cgi = pd.read_excel(args.class_index, engine="calamine") if args.class_index else pd.DataFrame(columns=range(9))
    sti = pd.read_excel(args.store_index, engine="calamine") if args.store_index else pd.DataFrame(columns=range(8))
    for path, what in ((args.class_index, "Class Group Index"), (args.store_index, "Store Index")):
        if not path:
            print(f"WARNING: no {what}; its mappings show as Unmapped")

    # ---- dimensions -------------------------------------------------------
    mcols = [c for _, c, _ in FACT_METRICS]
    loc = clean_location(loc, mcols)
    loc = loc.rename(columns={"Location ID": "loc", "Class Group ID": "cg", "Brand ID": "brand",
                              "Product Type ID": "pt"})
    # the cycle: Clearance Cycle (no clearance cycle = full price, any other cycle = clearance), or the older NCV ID
    # headings compared on letters only, so "Clearance Cycle Label ID", "clearance cycle label id" and the like all count
    lett = lambda c: re.sub(r"[^a-z]", "", str(c).lower())
    cyc = next((c for want in CYCLE_COLS for c in loc.columns if lett(c) == lett(want)), None)
    if cyc is None:
        raise SystemExit("LOCATION INFO: no Clearance Cycle (or NCV ID) column")
    loc = loc.rename(columns={cyc: "ncv"})
    blank_cycle = "No NCV" if lett(cyc) == "ncvid" else "(blank)"  # a blank Clearance Cycle is clearance
    loc["brand"] = loc["brand"].map(clean_str)
    loc["pt"] = loc["pt"].map(clean_str)
    loc["ncv"] = loc["ncv"].map(lambda v: clean_str(v, blank_cycle))
    # older NCV ID files keep their reading exactly (a label without "-<colour>" counted as full price)
    colour_of = ncv_colour if cyc == "NCV ID" else cycle_colour
    loc["colour"] = loc["ncv"].map(colour_of)

    for c in [c for _, c, _ in STYLE_METRICS] + ["Avg Sales Un L4Wks"]:
        if c in sty.columns:
            sty[c] = num(sty[c])
    miss = [c for _, c, _ in STYLE_METRICS if c not in sty.columns]
    if miss:
        raise SystemExit(f"STYLE INFO: missing column{'s' if len(miss) > 1 else ''} {', '.join(miss)}.")
    if not len(sty):
        raise SystemExit("STYLE INFO has no rows, so there is nothing to build. The live dashboard is unchanged.")
    sty["brand"] = sty["Brand"].map(clean_str)
    sty["pt"] = sty["pt"].map(clean_str)
    sty["colour"] = sty["Clearance Cycle"].map(cycle_colour)  # no clearance cycle = full price, any other = clearance

    # class groups (names and merch hierarchy from the Class Group Index, keyed on the class group code)
    cgi = class_index(cgi)
    cg_ids = sorted(set(cgi.index) | set(loc["cg"]) | set(sty["cg"]))
    # names only come from the Class Group Index; the cube export's own description is a fallback (the BigQuery view has none)
    cg_desc_fallback = dict(zip(loc["cg"], loc["Class Group DESC"])) if "Class Group DESC" in loc.columns else {}
    cgs = []
    for cid in cg_ids:
        if cid in cgi.index:
            r = cgi.loc[cid]
            tpc = f'{clean_str(r["tpc_id"])} {clean_str(r["tpc"])}'
            cgs.append({"id": int(cid), "desc": clean_str(r["desc"]), "gmd": gm_department(tpc, r["gmd"]),
                        "tpc": tpc,
                        "mcat": clean_str(r["mcat"]), "cat": clean_str(r["cat"]),
                        "mix": clean_str(r["mix"]), "remit": clean_str(r["remit"], "Unmapped")})
        else:
            cgs.append({"id": int(cid), "desc": clean_str(cg_desc_fallback.get(cid), str(cid)), "gmd": "Unmapped",
                        "tpc": "Unmapped", "mcat": "Unmapped", "cat": "Unmapped", "mix": "Unmapped", "remit": "Unmapped"})
    cg_index = {c["id"]: i for i, c in enumerate(cgs)}

    # locations (regions etc. from the Store Index; first block of columns)
    sti = store_index(sti)
    sti = sti.drop_duplicates("id").set_index("id")
    loc_names = dict(zip(loc["loc"], loc["Location DESC"])) if "Location DESC" in loc.columns else {}
    loc_ids = sorted(set(loc["loc"]))
    locs = []
    for lid in loc_ids:
        if lid in sti.index:
            r = sti.loc[lid]
            locs.append({"id": int(lid), "name": clean_str(r["name"]), "type": clean_str(r["type"]),
                         "region": clean_str(r["region"]), "cluster": clean_str(r["cluster"], "Unclustered"),
                         "fulfil": clean_str(r["fulfil"], "Not fulfilment"), "dj": clean_str(r["dj"], "Other")})
        else:
            locs.append({"id": int(lid), "name": clean_str(loc_names.get(lid), f"Location {lid}"), "type": "Unmapped",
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
    loc = loc[loc[mcols].abs().sum(axis=1) > 0]
    if not len(loc):
        raise SystemExit("LOCATION INFO has no rows with any figures, so there is nothing to build. Check the export's "
                         "filters and dates. The live dashboard is unchanged.")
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
    # summarised nationally by class group x brand x product type x clearance cycle colour.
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
    inbound = style_inbound(sty)
    for k, v in inbound.items():  # stock still to arrive keeps a style too
        keep |= v.abs() > 0
        sty["_in_" + k] = v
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
    # inbound units, when the export has them: in transit (sit), in transit + allocated (sia), on order (soo)
    for key in inbound:
        styles[key] = to_int32(sty["_in_" + key], False).tolist()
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
            if not asat:  # the MFP pages would have no current week: a new season not yet in the calendar
                raise SystemExit(f"Index MFP has no week for {args.season} {args.week}: add the new season's weeks to Index MFP "
                                 "(or upload the latest one) and rebuild. The live dashboard is unchanged.")
        cgs, mfp_meta, mfp_raw, bridge_table, _u = build_mfp(args.mfp, args.mfp_index, cgs, asat)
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

    # ---- Promotions ------------------------------------------------------------
    promo = None
    if args.promo:
        from promo import read_promo
        # TPCs the Class Group Index holds (so a new TPC's offers are kept), and the season being reported
        tpcs = {m.group(1) for m in (re.match(r"\s*([A-Z]\d{2,3})\b", c["tpc"]) for c in cgs) if m}
        half = next((h for h in ("Summer", "Winter") if (args.season or "").lower().startswith(h.lower())), None)
        fy = re.search(r"\b(\d{2})\b", args.season or "")
        promo, n_promo = read_promo(args.promo, tpcs=tpcs, half=half, fy=2000 + int(fy.group(1)) if fy else None, today=dt.date.today())
        print(f"promo: {n_promo:,} offers ({', '.join(x['code'] for x in promo['seasons'])}; TY {promo['ty']}, LY {promo['ly']})")
    # ---- Customer spend --------------------------------------------------------
    cs_gz = b""
    if args.cs:
        from cs import read_cs
        cgs, cs, n_cs = read_cs(args.cs, cgs)
        cs_gz = gzip.compress(json.dumps(cs, separators=(",", ":")).encode(), 9, mtime=0)
        print(f"customer spend: {n_cs:,} rows, {len(set(cs['d'])):,} days, as at day {cs['last']} (week {cs['wk']})")
    # ---- ASR (automatic replenishment) ---------------------------------------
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
        # descriptions: the BigQuery ASR view has none, so they come from the style data (by the same key)
        sdesc = sty.assign(_k=sty["_code"]).groupby("_k")["Style DESC"].first().map(lambda v: clean_str(v, ""))
        salt = _a.groupby("style")[["alt", "sup"]].first().reindex(asr["styles"]["code"])  # the SKU list's own names, for styles not in the style data
        asr["styles"]["desc"] = [d or sdesc.get(k, "") or a for d, k, a in zip(asr["styles"]["desc"], asr["styles"]["k"], salt["alt"])]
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
        sup = sty.assign(_k=sty["_code"]).groupby("_k")["Supplier"].first().map(clean_str).reindex(codes)
        sup = [s if isinstance(s, str) else (a or "Unknown supplier") for s, a in zip(sup, salt["sup"])]
        supl = sorted(set(sup))
        asr["suppliers"] = supl
        asr["styles"]["sup"] = [supl.index(s) for s in sup]
        # product type from the style data (the ASR extract has none); -1 = style not in the style data
        spt = sty.assign(_k=sty["_code"]).groupby("_k")["pt"].first().reindex(codes)
        asr["styles"]["pt"] = [p_ix.get(v, -1) if isinstance(v, str) else -1 for v in spt]
        # store view by supplier too, so the ASR supplier filter applies to it: location x class group x quintile x supplier
        from mfp import ASR_COLS
        keys = [k for k, _ in ASR_COLS]
        s_sup = dict(zip(asr["styles"]["code"], asr["styles"]["sup"]))
        l_ix = {l: i for i, l in enumerate(asr["locs"]["id"])}
        lq = _a.assign(sp=_a["style"].map(s_sup)).groupby(["loc", "ci", "qi", "sp"])[keys].sum().reset_index()
        asr["lq"] = {"l": lq["loc"].map(l_ix).tolist(), "c": lq["ci"].astype(int).tolist(), "q": lq["qi"].tolist(), "p": lq["sp"].astype(int).tolist(),
                     **{k: (np.round(lq[k].to_numpy(), 1).tolist() if k in ("sohr", "f13") else lq[k].to_numpy().astype(int).tolist()) for k in keys}}
        print(f"asr: {len(asr['styles']['code']):,} styles, {len(asr['sq']['s']):,} style x quintile rows")
        # ---- cover scenario: the file's own rows (style x location x quintile), and a cost per unit for each style ----
        # unit cost = the style's SOH WAC $ / SOH units from the style data; a style with no stock there takes its ASR
        # retail per unit (SOH $ / SOH units) x its class group's cost to retail ratio from the style data
        wc = sty.assign(_k=sty["_code"]).groupby("_k")[["SOH WAC $", "SOH Un"]].sum().reindex(codes)
        uc = (wc["SOH WAC $"] / wc["SOH Un"].where(wc["SOH Un"] > 0)).where(lambda v: v > 0).to_numpy(dtype=float, copy=True)
        cg_r = {}
        if "SOH $" in sty:
            g = sty.groupby("cg")[["SOH WAC $", "SOH $"]].sum()
            g = g[(g["SOH $"] > 0) & (g["SOH WAC $"] > 0)]
            cg_r = (g["SOH WAC $"] / g["SOH $"]).to_dict()
        ar = _a.groupby("style")[["sohr", "sohu"]].sum()
        ar_u = (ar["sohr"] / ar["sohu"].where(ar["sohu"] > 0)).reindex(asr["styles"]["code"]).to_numpy()
        src = []
        for i, ci in enumerate(asr["styles"]["cg"]):
            if np.isfinite(uc[i]):
                src.append(0)
                continue
            r = cg_r.get(cgs[ci]["id"])
            if r and np.isfinite(ar_u[i]):
                uc[i] = ar_u[i] * r; src.append(1)
            else:
                uc[i] = np.nan; src.append(2)
        asr["styles"]["uc"] = [round(float(v), 2) if np.isfinite(v) else None for v in uc]
        asr["styles"]["ucs"] = src  # 0 = style WAC, 1 = ASR retail x class group cost ratio, 2 = no cost
        s_ix = {s: i for i, s in enumerate(asr["styles"]["code"])}
        asr["rl"] = {"s": _a["style"].map(s_ix).astype(int).tolist(), "l": _a["loc"].map(l_ix).astype(int).tolist(), "q": _a["qi"].astype(int).tolist(),
                     **{k: _a[k].round().astype(int).tolist() for k in ("sohu", "sit", "soa", "soo")},
                     "f13": np.round(_a["f13"].to_numpy(), 2).tolist()}
        if asr["bySku"]:
            asr["rl"]["sku"] = _a["sku"].tolist()
        print(f"asr scenario: {len(_a):,} style x location x quintile rows; unit cost from style WAC for {src.count(0):,} styles, "
              f"class group ratio for {src.count(1):,}, none for {src.count(2):,}")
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
        # names: the BigQuery view has location IDs only, so they come from the store index (then the ID)
        sname = {l["id"]: l["name"] for l in locs if l.get("name") and l["name"] != "(blank)"}
        ol["lname"] = [n or sname.get(i) or f"Location {i}" for i, n in zip(ol["lid"], ol["lname"])]
        if "reg" in ol:  # a region file: Region IDs named from the store index, names spelt as the store index has them
            rid = {str(int(i)): clean_str(n) for i, n in zip(pd.to_numeric(sti["region_id"], errors="coerce"), sti["region"]) if i == i and clean_str(n, "")}
            canon = {l["region"].lower(): l["region"] for l in locs if l.get("region")}
            named = [rid.get(r, r) for r in ol["reg"]]
            named = [canon.get(r.lower(), r) for r in named]
            regs = sorted(set(named), key=lambda r: (r == "No region", r))
            ol["r"] = [regs.index(named[i]) for i in ol["r"]]
            ol["reg"] = regs
        bl = {b.lower(): i for i, b in enumerate(brands)}
        ol["bx"] = [bl.get(b.lower(), -1) for b in ol["brands"]]
        del ol["sups"]
        asr["ol"] = ol
        print(f"oos by location: {ol['n']:,} rows, " + (f"{len(ol['reg'])} regions" if "reg" in ol else f"{len(ol['lid'])} locations"))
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
        "ncvs": [{"name": v, "colour": c_ix[colour_of(v)]} for v in ncvs],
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
    # weekly reports take one file, or several when a big export is split (same layout; joined in order)
    ap.add_argument("--location", required=True, nargs="+")
    ap.add_argument("--style", required=True, nargs="+")
    ap.add_argument("--class-index", default="", help="Class Group Index; without it every class group shows as Unmapped")
    ap.add_argument("--store-index", default="", help="Store Index; without it every location shows as Unmapped")
    ap.add_argument("--out", default="weekly_dashboard.html")
    ap.add_argument("--season", default="", help='e.g. "Summer 26"; shown in the header')
    ap.add_argument("--week", default="", help='e.g. "Week 6"; shown in the header')
    ap.add_argument("--week-label", default="", help=argparse.SUPPRESS)
    ap.add_argument("--style-out", default="", help="write the style data to this file (next to --out) and load it on demand")
    ap.add_argument("--password", default="", help="encrypt the data behind a password (or set DASHBOARD_PASSWORD); never commit it")
    ap.add_argument("--image-cache", default="", help="JSON cache of Top 10 image look-ups (SerpApi)")
    ap.add_argument("--image-limit", type=int, default=30, help="max new SerpApi look-ups per build")
    ap.add_argument("--mfp", default="", nargs="+", help="MFP Upload workbook (Category report and WSSI)")
    ap.add_argument("--mfp-index", default="", help="MFP index workbook (calendar)")
    ap.add_argument("--mfp-asat", default="", help='as-at week code, e.g. "SH27 Wk18" (default: from --season/--week)')
    ap.add_argument("--mfp-bridge-out", default="", help="write the class group bridge used to this .xlsx")
    ap.add_argument("--aged", default="", nargs="+", help="Aged Health workbook (class group level)")
    ap.add_argument("--aged-bridge-out", default="", help="write the aged health class group bridge to this .xlsx")
    ap.add_argument("--oos-loc", default="", nargs="+", help="MYER OOS LOCATION: OOS by location, class group, supplier, brand and quintile, TY and LY")
    ap.add_argument("--promo", default="", nargs="+", help="Promotional activity sheet (offers by season and week)")
    ap.add_argument("--cs", default="", nargs="+", help="Customer Spend Report (day x class group: customer spend, B&M, online)")
    ap.add_argument("--asr", default="", nargs="+", help="ASR Sku list detail: one row per SKU, national (the older style x location x quintile extract still builds)")
    ap.add_argument("--artifact", action="store_true", help="omit the doctype wrapper (for claude.ai Artifact publishing)")
    build(ap.parse_args())
