# Weekly Reporting Suite

## Weekly trading dashboard

`dashboard/` builds a single, self-contained HTML dashboard from the weekly extracts.
All aggregation and ratio maths run in the browser, so every filter combination
recalculates on the spot. The built file opens offline in any current browser.

### Build

```bash
pip install pandas numpy python-calamine
python dashboard/build_dashboard.py \
  --location "LOCATION INFO.xlsx" \
  --style "STYLE INFO.xlsx" \
  --class-index "Class Group Index.xlsx" \
  --store-index "Store Index.xlsx" \
  --week-label "Week 18" \
  --out weekly_dashboard.html
```

The source data and the built HTML are git-ignored because they hold trading data
and this repository is public.

### Pages

| Page | Rows by |
| --- | --- |
| Product type | Product type |
| Brand | Brand |
| NCV cycle colour | NCV colour, or the full NCV cycle |
| Location | Location, region, store cluster, store type, David Jones index, fulfilment type |
| Merchandise | TPC, major category, category, class group, merchandise mix |
| Top 100 styles | Style (this year only), ranked by sales $, sales $ HTD, units or 2nd GP $ |

Filters across the top of every page: TPC, major category, category, class group and
merchandise mix (Class Group Index); region, store type, store cluster, fulfilment type,
David Jones index and location (Store Index); brand, product type, NCV colour and NCV cycle.
Merchandise and store filters cascade, so picking a TPC narrows the category lists.

### Column order (Product type, Brand, NCV, Location, Merchandise)

1. Sales units: LY, sell-thru LY, TY, sell-thru TY, var, var %
2. Sales $ (week): LY, TY, var, var %
3. Sales $ HTD: LY, TY, var, var %
4. Markdown: MD $ week, MD % of week sales, MD $ HTD, MD % of HTD sales
5. 2nd GP $ (week): LY, TY, var, var %, GP % TY, GP % LY
6. SOH at cost: LY, TY, var
7. SOH $ (retail): LY, TY, var
8. SOH units: LY, TY, var

### Definitions

- No suffix = the week just finished. HTD = half (season) to date. LY / Comp LY = same period last year.
- Sell-thru = sales units ÷ (sales units + closing SOH units).
- Var % = (TY − LY) ÷ |LY|, blank when LY is zero.
- MD % = MD $ ÷ sales $ (week), and MD $ HTD ÷ sales $ HTD.
- GP % = 2nd GP $ ÷ sales $ (week).
- SOH at cost = `SOH WAC $`.
- SOH $ (retail) only exists in the style extract. The build spreads it onto location rows by
  SOH cost share within class group × brand × product type × NCV colour. Totals at that grain
  match the style extract exactly; the split by location and NCV month is an estimate.
- The Top 100 page uses the style extract, which has no location, so store filters are disabled there.
