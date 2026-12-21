"""Copies of the synthetic exports in the BigQuery view layouts (see the BigQuery table plan): headings on row 1,
only the kept columns, IDs without names, style data and ASR at style colour level. The Class Group Index moves
two class groups to new TPCs (B15 Cosmetics, B50 Homewares) so the GM Department level has more than one
department, and the Store Index is in the plan's eight-column layout.

Usage: python plan_fixtures.py <fixtures dir> <out dir>
"""
import sys

import pandas as pd

PLAN_STYLE = ["Class Group ID", "Brand", "Supplier", "Clearance Cycle", "Style Colour", "Style Colour description", "Product Type",
              "Primary Colour", "Supplier Colour", "Replen-Quintile", "Replenishment Ind", "# Weeks Ranged", "Avg Sales Un L4Wks", "Online Sales Un",
              "Sales Un", "Sales Un Comp LY", "Sales Un HTD", "Sales Un HTD LY", "2nd GP $", "2nd GP $ HTD", "MD $", "MD $ HTD",
              "Online Sales $", "Online Sales $ HTD", "Sales $", "Sales $ Comp LY", "Sales $ HTD", "Sales $ HTD LY", "SOH Un",
              "SOH Un Comp LY", "SOH WAC $", "SOH $", "Aged >6Mth SOH WAC $"]
OOS = ["Location ID", "Class Group ID", "Supplier DESC", "Brand ID", "Quintile SHORT_DESC", "Sku Count", "Sku/Loc Count", "SKU Count LY",
       "Sku/Loc Count LY", "OOS Count", "OOS Count LY", "Sales Gross Un", "SOH $", "SOH Un", "SIT Un", "SOO Un", "SOA Un", "SOH WAC $",
       "13 Wk Avg Gross Sales Un / Sku Loc", "Aged SOH WAC $ (>=26Wks)"]
PROMO = ["Season", "Week", "Campaign", "Event Description", "OFFER name", "tpc_name", "business_name", "start_date", "end_date",
         "Offer status", "online", "store_availability", "perc_est_sales_mix_offer_to_event"]
NEW_TPC = {0: ("B15", "Cosmetics"), 1: ("B50", "Homewares")}  # class index rows moved to non-apparel TPCs


def sc(code):
    return f"{int(code)}-01"


def main(fx, out):
    w = lambda df, name: df.to_excel(f"{out}/{name}", index=False)
    loc = pd.read_excel(f"{fx}/LOCATION INFO.xlsx", header=2)
    loc = loc.drop(columns=["Location DESC", "Class Group DESC", "Avg Sales Un L4Wks", "Online Sales Un", "Online Sales $", "Online Sales $ HTD"], errors="ignore")
    # NCV ID is replaced by the clearance cycle (headed Clearance Cycle Label ID): "No Clearance Cycle" = full price, a colour = that clearance cycle
    cyc = loc.pop("NCV ID").map(lambda v: "No Clearance Cycle" if str(v) in ("No NCV", "nan") else str(v).rsplit("-", 1)[-1].strip().title())
    loc.insert(4, "Clearance Cycle Label ID", cyc)  # the heading as the BigQuery view names it
    w(loc, "LOCATION INFO.xlsx")

    sty = pd.read_excel(f"{fx}/STYLE INFO.xlsx", header=2)
    c = list(sty.columns)
    sty = sty.rename(columns={c[0]: "Class Group ID", c[3]: "_sid", c[4]: "Supplier", c[5]: "Clearance Cycle", c[6]: "Style Colour",
                              c[7]: "Style Colour description", "Product Type ID": "Product Type", "Primary Colour ID": "Primary Colour",
                              "Supplier Colour ID": "Supplier Colour", "Replen-Quintile ID": "Replen-Quintile",
                              "Replenishment Ind ID": "Replenishment Ind"})
    sty["Style Colour"] = sty["Style Colour"].map(sc)
    sty = sty.rename(columns={"# of wks ranged": "# Weeks Ranged"})
    if "# Weeks Ranged" not in sty.columns:
        sty["# Weeks Ranged"] = None
    # optional columns the build reads; the plan view has in transit and allocated as one column
    if "SIT Un" in sty.columns and "SOA Un" in sty.columns:
        sty["SIT Un + SOA Un"] = sty["SIT Un"] + sty["SOA Un"]
    extra = [x for x in ("SIT Un", "SIT Un + SOA Un", "SOO Un") if x in sty.columns]
    sty = sty[PLAN_STYLE + extra]
    # SKU joins to Style Colour: every third row is keyed on SKU instead (as Cosmetics and Hardgoods rows are)
    sku = sty.index % 3 == 2
    sty.insert(sty.columns.get_loc("Style Colour description") + 1, "SKU", sty["Style Colour"].where(sku))
    sty.insert(sty.columns.get_loc("SKU") + 1, "SKU description", sty["Style Colour description"].where(sku))
    sty.loc[sku, ["Style Colour", "Style Colour description"]] = None
    w(sty, "STYLE INFO.xlsx")

    asr = pd.read_excel(f"{fx}/ASR OOS.xlsx")
    asr = asr.drop(columns=[c for c in asr.columns if str(c).startswith("Unnamed")]).rename(columns={"Style": "Style Colour"})
    asr["Style Colour"] = asr["Style Colour"].map(sc)
    sku = asr.index % 3 == 2  # SKU joins to Style Colour here too
    asr.insert(1, "SKU", asr["Style Colour"].where(sku))
    asr.loc[sku, "Style Colour"] = None
    w(asr, "ASR OOS.xlsx")

    w(pd.read_excel(f"{fx}/MYER OOS LOCATION.xlsx")[OOS], "MYER OOS LOCATION.xlsx")

    raw = pd.read_excel(f"{fx}/MFP Upload.xlsx", header=None)
    head = raw.iloc[1].tolist()
    m = raw.iloc[2:].copy()
    m.columns = ["Week", "cg", "Regular or clearance"] + head[3:]
    m[["Week", "cg"]] = m[["Week", "cg"]].ffill()
    m.insert(1, "Class Group ID", m.pop("cg").astype(str).str.extract(r"^\s*(\d+)")[0].astype(int))
    w(m, "MFP Upload.xlsx")

    a = pd.read_excel(f"{fx}/Aged Health.xlsx", header=None, skiprows=2)
    a = a[pd.to_numeric(a[0], errors="coerce").notna()]
    w(pd.DataFrame({"Class Group": a[0].astype(int), "Aged Stock Over 6Mths LY $": a[2], "Aged Stock Over 6Mths TY $": a[3],
                    "Aged Stock Mix % LY": a[6], "Aged Stock Mix % TY": a[7], "Full Priced aged TY $": a[9], "Full Priced aged var $": a[10],
                    "Full Priced TY mix %": a[12], "Clearance aged TY $": a[13], "Clearance aged var $": a[14], "Clearance TY mix %": a[16]}),
      "Aged Health.xlsx")

    w(pd.read_excel(f"{fx}/Promo.xlsx")[PROMO], "Promo.xlsx")

    cs = pd.read_excel(f"{fx}/Customer Spend Report.xlsx")
    cs = cs.rename(columns={"Customer Spend $ POS": "B&M", "Customer Spend $ ORDERS": "Online Spend"})
    cs[["Day", "Class Group", "Week", "Customer Spend $", "B&M", "Online Spend", "Parent Brand"]].to_excel(
        f"{out}/Customer Spend Report.xlsx", index=False, sheet_name="Customer spend")

    cgi = pd.read_excel(f"{fx}/Class Group Index.xlsx")
    for i, (tid, tname) in NEW_TPC.items():
        cgi.iloc[i, 2], cgi.iloc[i, 3] = tid, tname
    w(cgi, "Class Group Index.xlsx")

    sti = pd.read_excel(f"{fx}/Store Index.xlsx")
    sti = sti.iloc[:, [0, 1, 2, 3, 4, 5, 8, 9]]
    sti.columns = ["Location ID", "Location name", "Store type", "Region ID", "Region", "Store cluster", "Fulfilment type", "David Jones index"]
    w(sti, "Store Index.xlsx")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
