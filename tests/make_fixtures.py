"""Synthetic test data for the dashboard build, shaped like the real weekly extracts.

Every name and number here is made up (random, seeded), so the files are safe for this public repo and
for CI logs. Layouts (title rows, header rows, column order, merged-style blank columns) copy the real
extracts so the build's readers are exercised the same way.

Usage: python tests/make_fixtures.py OUT_DIR
"""
import datetime as dt
import pathlib
import random
import sys

import pandas as pd

R = random.Random(20261203)
TPCS = [("B20", "Footwear & Accessories"), ("B25", "Intimate Apparel"), ("B30", "Childrens"), ("B40", "Menswear"), ("B45", "Womens Apparel")]
MIXES = ["MEBs", "National Brand", "Merchandise Concession"]
PREFIX = {"MEBs": "PB", "National Brand": "NB", "Merchandise Concession": "NT"}
# Calvin Klein's three share a first word, so Style info merges them; The Grinch and The Lion King only share "The"
BRANDS = ["Alpha", "Calvin Klein", "Calvin Klein Jeans", "Calvin Klein Women", "The Grinch", "The Lion King",
          "Bravo", "Charlie", "Delta", "Echo", "Foxtrot", "Golf"]
PTS = ["Top", "Dress", "Jeans", "Shirt", "T-Shirt", "Bra", "Sandals", "Boots", "Jacket", "Shorts"]
NCVS = ["No NCV", "NCV JAN 2027-Orange", "NCV FEB 2027-Red", "NCV DEC 2026-Blue"]
REGIONS = [(10, "VIC"), (20, "NSW"), (30, "QLD"), (40, "SA"), (50, "WA")]
QUINTILES = ["A", "B", "C", "D", "E"]


def class_groups():
    cgs = []
    for i in range(30):
        tid, tname = TPCS[i % len(TPCS)]
        mix = MIXES[i % 3]
        cat = f"{tid}{i % 4} Category {i % 4}"
        cgs.append({"id": 1000 + i * 37, "desc": f"{PREFIX[mix]} CLASS GROUP {i:02d}{' CNC' if mix == MIXES[2] else ''}",
                    "tpc_id": tid, "tpc": tname, "cat_id": cat.split()[0], "cat": " ".join(cat.split()[1:]) + f" {tid}",
                    "mcat_id": f"M{tid[1:]}", "mcat": f"{tname} major", "mix": mix})
    return cgs


def stores():
    out = []
    for i in range(1, 25):
        rid, rname = REGIONS[i % len(REGIONS)]
        typ = "ONLINE STORE" if i == 24 else ("WAREHOUSES" if i == 23 else "BNM STORES")
        dj = "2026 Closure" if i % 6 == 0 and typ == "BNM STORES" else ("DJs Store" if i % 4 == 0 else None)
        out.append({"id": i, "name": f"Store {i:02d}", "type": typ, "region_id": rid, "region": rname,
                    "cluster": ["Flagship", "Premium", "Core"][i % 3], "fulfil": "Fulfilment Location" if i % 5 == 0 else None, "dj": dj})
    return out


def money(base):
    return round(base * R.uniform(0.4, 1.6), 2)


def extract_frame(header, rows, title="Location Detail"):
    """Real extracts: a title row, a blank row, then the header row."""
    width = len(header)
    pad = lambda r: list(r) + [None] * (width - len(r))
    return pd.DataFrame([pad([title]), pad([]), list(header)] + [list(r) for r in rows])


MEAS = ["Avg Sales Un L4Wks", "Online Sales Un", "Sales Un", "Sales Un Comp LY", "Sales Un HTD", "Sales Un HTD LY",
        "2nd GP $", "2nd GP $ Comp LY", "2nd GP $ HTD", "2nd GP $ HTD LY", "MD $", "MD $ LY", "MD $ HTD", "MD $ HTD LY",
        "Online Sales $", "Online Sales $ HTD", "Sales $", "Sales $ Comp LY", "Sales $ HTD", "Sales $ HTD LY",
        "SOH Un", "SOH Un Comp LY", "SOH WAC $", "SOH WAC $ Comp LY"]


def measures(scale):
    su, sly = R.randint(0, 40) * scale, R.randint(0, 40) * scale
    price = R.uniform(20, 120)
    s, s_ly = round(su * price, 2), round(sly * price * R.uniform(0.8, 1.1), 2)
    htd, htd_ly = round(s * R.uniform(12, 20), 2), round(s_ly * R.uniform(12, 20), 2)
    gp = lambda v: round(v * R.uniform(0.25, 0.45), 2)
    md = lambda v: round(v * R.uniform(0.0, 0.4), 2)
    soh = R.randint(0, 200) * scale
    v = {"Avg Sales Un L4Wks": round(su * R.uniform(0.7, 1.3), 1), "Online Sales Un": su // 5, "Sales Un": su, "Sales Un Comp LY": sly,
         "Sales Un HTD": su * 17, "Sales Un HTD LY": sly * 17, "2nd GP $": gp(s), "2nd GP $ Comp LY": gp(s_ly), "2nd GP $ HTD": gp(htd),
         "2nd GP $ HTD LY": gp(htd_ly), "MD $": md(s), "MD $ LY": md(s_ly), "MD $ HTD": md(htd), "MD $ HTD LY": md(htd_ly),
         "Online Sales $": round(s / 5, 2), "Online Sales $ HTD": round(htd / 5, 2), "Sales $": s, "Sales $ Comp LY": s_ly,
         "Sales $ HTD": htd, "Sales $ HTD LY": htd_ly, "SOH Un": soh, "SOH Un Comp LY": int(soh * R.uniform(0.7, 1.3)),
         "SOH WAC $": round(soh * price * 0.45, 2), "SOH WAC $ Comp LY": round(soh * price * 0.42, 2)}
    return v


def location_info(cgs, sts):
    header = ["Location ID", "Location DESC", "Class Group ID", "Class Group DESC", "Brand ID", "Product Type ID", "NCV ID"] + MEAS + \
             ["Demand Un", "Demand Un Comp LY", "Demand Un HTD", "Demand Un HTD LY"]
    rows = []
    for st in sts:
        for cg in cgs:
            for _ in range(R.randint(1, 4)):
                m = measures(1)
                d = m["Sales Un"] + R.randint(0, 3)
                rows.append([st["id"], st["name"], cg["id"], cg["desc"], R.choice(BRANDS), R.choice(PTS), R.choice(NCVS)] +
                            [m[k] for k in MEAS] + [d, d, d * 17, d * 16])
    return extract_frame(header, rows)


def style_info(cgs):
    header = ["Class Group", None, "Brand", "Supplier", None, "Clearance Cycle Label", "Style", None, "Product Type ID", "Primary Colour ID",
              "Supplier Colour ID", "Replen-Quintile ID", "Replenishment Ind ID"] + MEAS + ["SOH $", "SOH $ Comp LY", "Aged <6Mth SOH $", "Aged >6Mth SOH WAC $", "# of Wks Ranged", "SIT Un", "SOO Un", "SOA Un"]
    rows, styles = [], []
    for k in range(400):
        cg = cgs[k % len(cgs)]
        code = 100000000 + k * 7919
        m = measures(8)
        soh = m["SOH WAC $"] * 2.2
        styles.append((code, cg))
        rows.append([cg["id"], cg["desc"], R.choice(BRANDS), 4500000 + k % 25, f"SUPPLIER {k % 25:02d} PTY LTD",
                     R.choice(["No Clearance Cycle Label", "Orange", "Red"]), code, f"Style {k:03d} {R.choice(PTS)}", R.choice(PTS),
                     R.choice(["Black", "White", "Navy"]), R.choice(["Black", "Ivory", "Indigo"]), R.choice(QUINTILES + ["No Replen-Quintile"]),
                     R.choice(["Replenishment", "No Replenishment IND"])] + [m[x] for x in MEAS] + [round(soh, 2), round(soh * 0.9, 2), round(soh * 0.7, 2), round(m["SOH WAC $"] * 0.2, 2), k % 26 + 1, k % 7, (k * 3) % 40, k % 5])
    return extract_frame(header, rows), styles


def class_index(cgs):
    # leave the last two out so the build exercises its bridging of unindexed class groups
    # Remit is the optional tenth column; one class group in seven is left blank to exercise "Unmapped", and one in seven
    # has the same remit as its GM Department (Apparel), which Consumer Spend doesn't repeat as its own line
    rows = [[c["id"], c["desc"], c["tpc_id"], c["tpc"], c["cat_id"], c["cat"], c["mcat_id"], c["mcat"], c["mix"],
             None if k % 7 == 3 else "Apparel" if k % 7 == 5 else f"Remit {'ABC'[k % 3]}"] for k, c in enumerate(cgs[:-2])]
    return pd.DataFrame(rows, columns=["Class Group ID", "Class Group DESC", "Planning TPC ID", "Planning TPC DESC", "Planning Category ID",
                                       "Planning Category DESC", "Planning Major Category ID", "Planning Major Category DESC", "Merchandise Mix ID",
                                       "Remit"])


def store_index(sts):
    rows = [[s["id"], s["name"], s["type"], s["region_id"], s["region"], s["cluster"], s["id"], s["name"], s["fulfil"], s["dj"]] for s in sts]
    return pd.DataFrame(rows, columns=["Location", "Location Name", "Store Type", "Region", "Region Name", "Store Cluster", "Location",
                                       "Location Name", "Fulfilemnt Type", "David Jones Index"])


MFP_COLS = ["BU WP Sls inc Conc R", "BU LY Sls inc Conc R", "BU BD Sls inc Conc R", "BU CP Sls inc Conc R",
            "BU WP 2nd GP inc Conc $", "BU LY 2nd GP inc Conc $", "BU BD 2nd GP inc Conc $", "BU CP 2nd GP inc Conc $",
            "BU WP Deals in 2nd GP $", "BU LY Deals in 2nd GP $", "BU BD Deals in 2nd GP $", "BU CP Deals in 2nd GP $",
            "BU WP Ttl MD R", "BU LY Ttl MD R", "BU CP Ttl MD R", "BU BD Ttl MD R", "BU WP Int C", "BU LY Int C", "BU CP Int C", "BU BD Int C",
            "BU WP CSOH C", "BU LY CSOH C", "BU BD CSOH C", "BU CP CSOH C",
            "BU WP Sls U", "BU LY Sls U", "BU WP CSOH U", "BU LY CSOH U", "BU WP Sls C", "BU LY Sls C", "BU BD Sls C", "BU CP Sls C"]
SC_RATE = 0.97  # the fixture's sales at cost (Sls C) = 0.97 x (sales - 2nd GP + deals), so it differs from the worked-out figure
MONTHS = ["AUG", "SEP", "OCT", "NOV", "DEC", "JAN"]


def week_codes():
    return [("SH27", "Summer", w) for w in range(1, 27)] + [("WH27", "Winter", w) for w in range(1, 28)]


def mfp_index():
    width = 10
    rows = [[None, "Australia"] + [None] * 8, [None, "Season", "Quarter", "Month", "Week"] + [None] * 5]
    for i, (h, season, w) in enumerate(week_codes()):
        rows.append([f"{h} Wk{w:02d}", season, f"Qtr {(w - 1) // 7 + 1}", MONTHS[min(5, (w - 1) // 5)], f"{season[0]}{w:02d}", None, None, None,
                     MFP_COLS[i] if i < len(MFP_COLS) else None, None])
    return pd.DataFrame(rows, columns=range(width))


def mfp_upload(cgs, asat_week=18, weeks=26):
    rows = [["Australia"] + [None] * (len(MFP_COLS) + 2), ["Label|Label"] * 3 + MFP_COLS]
    extra = [{"id": 9001, "desc": "NB MFP ONLY GROUP"}]  # only in the MFP: bridged by nearest class group
    for k, (h, season, w) in enumerate(week_codes()[:weeks]):
        first = True
        for cg in cgs + extra:
            for rc in ("Regular", "Clearance"):
                base = R.uniform(20000, 90000) * (0.25 if rc == "Clearance" else 1)
                ly, bd, cp = base * R.uniform(0.85, 1.15), base * R.uniform(0.9, 1.1), base * R.uniform(0.9, 1.1)
                ty = base if k < asat_week else cp
                gp = lambda v: v * R.uniform(0.3, 0.42)
                stock = base * 6
                vals = [ty, ly, bd, cp, gp(ty), gp(ly), gp(bd), gp(cp), 0, 0, 0, 0, ty * 0.1, ly * 0.1, cp * 0.1, bd * 0.1,
                        base * 0.5, ly * 0.5, cp * 0.5, bd * 0.5, stock, stock * 1.05, stock * 0.98, stock * 1.02]
                per = 20 if cg.get("mix") == "Merchandise Concession" else 45  # concessions sell cheaper units, so an ASP that counts them shows
                vals += [ty / per, ly / per, stock / 30, stock * 1.05 / 30] + [SC_RATE * (vals[k] - vals[k + 4] + vals[k + 8]) for k in range(4)]
                # the real extract formats some cells as "1,234" text
                vals = [f"{v:,.0f}" if j % 5 == 1 else round(v) for j, v in enumerate(vals)]
                rows.append([f"{h} Wk{w:02d}" if first else None, f"{cg['id']} {cg['desc']}" if rc == "Regular" else None, rc] + vals)
                first = False
    return pd.DataFrame(rows)


def aged_health(cgs):
    rows = [["Class Group", None, "Aged Stock Over 6M", None, None, None, "Aged Stock Mix % (WAC)", None, None, "Full Priced", None, None, None, "Clearance", None, None, None],
            [None, None, "LY", "TY", "var $", "var %", "LY Mix %", "TY Mix %", "var", "TY", "var $", "var %", "TY mix %", "TY", "var $", "var %", "TY mix %"]]
    body = []
    for cg in cgs:
        ly, ty = R.uniform(50000, 900000), R.uniform(50000, 900000)
        mly, mty = R.uniform(0.1, 0.3), R.uniform(0.1, 0.3)
        fp = ty * R.uniform(0.4, 0.7); cl = ty - fp
        body.append([cg["id"], cg["desc"].replace("PB ", "").replace("NB ", ""), ly, ty, ty - ly, (ty - ly) / ly, mly, mty, mty - mly,
                     fp, fp * 0.1, 0.1, fp / ty, cl, cl * 0.05, 0.05, cl / ty])
    tot = [sum(r[i] for r in body) if i in (2, 3, 4, 9, 10, 13, 14) else None for i in range(17)]
    tot[0] = "Total"
    return pd.DataFrame(rows + [tot] + body)


OL_HEAD = ["Location ID", "Location DESC", "Class Group ID", "Class Group DESC", "Supplier ID", "Supplier DESC", "Brand ID", "Quintile SHORT_DESC",
           "Sku Count", "Sku/Loc Count", "SKU Count LY", "Sku/Loc Count LY", "OOS Count", "OOS %", "OOS Count LY", "OOS % LY",
           "13 Wk Avg Gross Sales (inc GST) $", "Sales Gross $ (inc GST)", "Sales Gross Un", "2nd GP $", "SOH $", "SOH Un", "SIT Un", "SOO Un", "SOA Un",
           "SOH WAC $", "SOH WAC Margin %", "13 Wk Avg Gross Sales Un / Sku Loc", "Repl Avg SOH Un per SKU/Loc", "13 Wk Avg WksCover",
           "Aged SOH Un (>=26Wks)", "Aged SOH Un (>= 26Wks) %", "Aged SOH Un (>=52Wks)", "Aged SOH Un (>= 52Wks) %",
           "Aged SOH WAC $ (>=26Wks)", "Aged SOH WAC $ (>=26Wks) %", "Aged SOH WAC $ (>=52Wks)", "Aged SOH WAC $ (>=52Wks) %"]


def oos_location(cgs, sts):
    """MYER OOS LOCATION: location x class group x supplier x brand x quintile, TY and LY counts."""
    rows = [OL_HEAD]
    for st in sts:
        for cg in cgs[:12]:
            sup = 4500000 + cg["id"] % 7
            for q in QUINTILES:
                sk = R.randint(2, 20); sl = sk * R.randint(1, 3); sly = max(1, sl + R.randint(-3, 3))
                oos = R.randint(0, max(1, sl // 6)); oly = R.randint(0, max(1, sly // 8)); soh = R.randint(0, 80)
                r13 = round(R.uniform(0, 6), 4); wc = soh / (r13 * sk / 13) if r13 else 0
                rows.append([st["id"], st["name"], cg["id"], cg["desc"], sup, f"Supplier {sup % 10}", BRANDS[cg["id"] % len(BRANDS)], q,
                             sk, sl, sk, sly, oos, oos / sl, oly, oly / sly, R.uniform(50, 900), R.uniform(0, 900), R.randint(0, 20), R.uniform(0, 300),
                             soh * R.uniform(30, 90), soh, R.randint(0, 5), R.randint(0, 5), R.randint(0, 5), soh * R.uniform(10, 40), 0.6,
                             r13, soh / sk, wc, 0, 0, 0, 0, R.uniform(0, 200), 0, 0, 0])
    return pd.DataFrame(rows)


def asr_oos(styles, sts):
    head = ["Style", None, "Location", None, "Quintile", "Class Group", "SOH $", "SOH Un", "SIT Un", "SOA Un", "SOO Un",
            "Sales Gross Un Last 13 Wks", "Repl Fcst Un (Next 13 Wk)", "Sku/Loc Count", "OOS Count"]
    rows = [head]
    for code, cg in styles[:150]:
        for st in sts[:12]:
            q = R.choice(QUINTILES)
            soh = R.randint(0, 30)
            rows.append([code, f"Style {code % 1000}", st["id"], st["name"], q, cg["id"], soh * R.uniform(30, 90), soh, R.randint(0, 5),
                         R.randint(0, 3), R.randint(0, 10), R.randint(0, 40), round(R.uniform(0, 45), 4), R.randint(1, 8), R.randint(0, 2)])
    # a warehouse too (own random stream, so the other fixtures stay as they were)
    import random
    w = random.Random(7)
    wh = [st for st in sts if st["type"] == "WAREHOUSES"][:1]
    for code, cg in styles[:150]:
        for st in wh:
            rows.append([code, f"Style {code % 1000}", st["id"], st["name"], w.choice(QUINTILES), cg["id"], 900.0, 30, 0, 0, 0, 0, 0.0, w.randint(1, 8), w.randint(0, 3)])
    return pd.DataFrame(rows)


def promo():
    cols = ["Season", "Week", "Campaign", "Event Description", "Offer ID", "event_id", "OFFER name", "tpc_name", "business_name", "duration",
            "start_date", "end_date", "Offer status", "run_in_store_if_not_external", "external_medium", "approval_only_in_store",
            "approval_selected_external", "add_item_required", "new_offer", "online", "exception", "store_availability", "store_distribution",
            "exclusions", "terms_and_conditions", "three_pl_availability", "ndc_availability", "is_locked", "marketing_medium", "promo_id",
            "comp_id", "promo_load_by_date", "promo_loaded_by_user", "promo_approved_by_user", "submitted_by_user", "submitted_by_role",
            "user_comments", "pricing_comments", "created_by", "created_at", "modified_by", "modified_at",
            "perc_est_sales_mix_offer_to_event", "perc_est_gp_mix_offer_to_event"]
    tpcs = [f"{t} - {n}" for t, n in TPCS] + ["B70 - Concessions", "B15 - Cosmetics", "Cross Company - All"]
    biz = {"B70 - Concessions": ["Men's Concessions", "Women's Apparel Concessions", "Accessorie Concessions"]}
    rows = []
    for season, start in (("SH26", dt.date(2025, 7, 27)), ("SH27", dt.date(2026, 7, 26))):
        for w in range(1, 27 if season == "SH26" else 20):
            wk0 = start + dt.timedelta(days=7 * (w - 1))
            for k in range(R.randint(3, 8)):
                t = R.choice(tpcs)
                a = wk0 + dt.timedelta(days=R.randint(0, 4)); b = a + dt.timedelta(days=R.randint(2, 12))
                depth = R.choice([20, 25, 30, 40, 50])
                camp = R.choice(["Instore Tactical", "Brand Event", "Catalogue"])
                ev = f"{season} Wk{w:02d} MON - {camp} - {'3-Day Offers' if k % 2 else 'Duration Offers'}"
                rows.append([season, f"Wk{w:02d}", camp, ev,
                             300000000 + len(rows), 200000000 + w, R.choice([f"{depth}% off selected styles", f"Save {depth}% on full price", "Bonus gift with purchase", f"MYER one Members {depth}% off selected styles"]),
                             t, R.choice(biz.get(t, [t.split(" - ")[-1] + " Business"])), (b - a).days + 1,
                             pd.Timestamp(a), pd.Timestamp(b), R.choice(["Closed", "Approved", "Live"])] + ["Y"] * 6 + [R.choice(["Y", "N"]), "Y",
                             R.choice(["All Stores", "Selected Stores"])] + [None] * 20 + [round(R.uniform(0, 0.4), 4), round(R.uniform(0, 0.4), 4)])
    # winter halves on their own random stream (so the summer rows stay as they were): WH26 is last financial
    # year's winter (no WH27 yet); WH25 is two financial years back and is dropped by the build
    wr = random.Random(11)
    for season, start, weeks in (("WH25", dt.date(2025, 1, 26), 4), ("WH26", dt.date(2026, 1, 25), 26)):
        for w in range(1, weeks + 1):
            wk0 = start + dt.timedelta(days=7 * (w - 1))
            for k in range(wr.randint(2, 5)):
                t = wr.choice(tpcs[:5])
                a = wk0 + dt.timedelta(days=wr.randint(0, 4)); b = a + dt.timedelta(days=wr.randint(2, 9))
                depth = wr.choice([20, 30, 40, 50])
                camp = wr.choice(["Winter Warmers", "Mid Season Sale", "Stocktake Sale"])
                ev = f"{season} Wk{w:02d} SUN - {camp} - {'7-Day Offers' if k % 2 else 'Duration Offers'}"
                rows.append([season, f"Wk{w:02d}", camp, ev, 300000000 + len(rows), 200000000 + w, f"{depth}% off selected styles",
                             t, t.split(" - ")[-1] + " Business", (b - a).days + 1, pd.Timestamp(a), pd.Timestamp(b), "Closed"]
                            + ["Y"] * 6 + ["Y", "Y", "All Stores"] + [None] * 20 + [0.1, 0.1])
    return pd.DataFrame(rows, columns=cols)


def customer_spend(cgs):
    """Customer Spend Report, laid out as the "Consumer Spend for Dashboard" cube export: day x class group x parent
    brand, the class group name in an unheaded column, Day as text ("Sun 27/07/25"), B&M and online as Customer Spend $
    POS and ORDERS. LY season (SH26) in full; TY (SH27) to the Saturday of week 18. Some class groups are one brand
    (plus Off Range Keycode: only the class group shows); one has Calvin Klein, Calvin Klein Jeans and Calvin Klein
    Women (merged under Calvin Klein)."""
    cols = ["Day", "Class Group", "", "Half Year", "Week", "Weekday", "Parent Brand", "Sales $", "1st GP $", "Sales Un",
            "Customer Spend $", "Customer Spend $ POS", "Customer Spend $ ORDERS"]
    cg_brands = {c["id"]: ([BRANDS[0], "Off Range Keycode"] if j % 3 == 0 else ["Calvin Klein", "Calvin Klein Jeans", "Calvin Klein Women", "Alpha"] if j == 1
                           else [BRANDS[(j + k) % len(BRANDS)] for k in range(2 + j % 2)]) for j, c in enumerate(cgs[:12])}
    rows, rc = [], random.Random(7)
    for season, start, n in (("SH26", dt.date(2025, 7, 27), 182), ("SH27", dt.date(2026, 7, 26), 126)):
        for k in range(n):
            day = start + dt.timedelta(days=k)
            for c in cgs[:12]:
                bs = cg_brands[c["id"]]
                for bi, br in enumerate(bs):
                    bm = round(rc.uniform(500, 20000) * (1.3 if day.weekday() in (4, 5) else 1) / len(bs) * (1.6 if bi == 0 else 1), 2)
                    on = round(rc.uniform(0, 6000) / len(bs), 2)
                    rows.append([day.strftime("%a %d/%m/%y"), c["id"], c["desc"], season, f"Wk{k // 7 + 1:02d}", day.strftime("%a"), br,
                                 round((bm + on) / 1.25, 2), round((bm + on) / 2.5, 2), rc.randint(1, 300), bm + on, bm, on])
    return pd.DataFrame(rows, columns=cols)


def main(out):
    out = pathlib.Path(out); out.mkdir(parents=True, exist_ok=True)
    cgs, sts = class_groups(), stores()
    w = lambda df, name, header: df.to_excel(out / name, index=False, header=header)
    w(location_info(cgs, sts), "LOCATION INFO.xlsx", False)
    sty, styles = style_info(cgs)
    w(sty, "STYLE INFO.xlsx", False)
    w(class_index(cgs), "Class Group Index.xlsx", True)
    w(store_index(sts), "Store Index.xlsx", True)
    with pd.ExcelWriter(out / "Index MFP.xlsx") as x:
        pd.DataFrame([["Australia"]]).to_excel(x, sheet_name="99.All Measures_1", index=False, header=False)
        mfp_index().to_excel(x, sheet_name="Sheet1", index=False, header=False)
    w(mfp_upload(cgs), "MFP Upload.xlsx", False)
    w(aged_health(cgs), "Aged Health.xlsx", False)
    w(asr_oos(styles, sts), "ASR OOS.xlsx", False)
    w(oos_location(cgs, sts), "MYER OOS LOCATION.xlsx", False)
    w(promo(), "Promo.xlsx", True)
    customer_spend(cgs).to_excel(out / "Customer Spend Report.xlsx", index=False, sheet_name="Data CUBE DNCG_Brand_ProdType_")
    w(mfp_upload(cgs, weeks=53), "MFP Upload year.xlsx", False)  # the whole year (last, so the files above don't change)
    print("fixtures written to", out)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "tests/fixtures")
