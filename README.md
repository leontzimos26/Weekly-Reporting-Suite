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
| Top 100 styles | Style (this year only), ranked by sales $, units or 2nd GP $ for the chosen period |

Filters across the top of every page: TPC, major category, category, class group and
merchandise mix (Class Group Index); region, store type, store cluster, fulfilment type,
David Jones index and location (Store Index); brand, product type, NCV colour and NCV cycle.
Merchandise and store filters cascade, so picking a TPC narrows the category lists.

### Column order (Product type, Brand, NCV, Location, Merchandise)

A Week / HTD switch on every page sets the period for the sales, markdown and GP columns.

1. Sales units: LY, sell-thru LY, TY, sell-thru TY, var, var %
2. Sales $: LY, TY, var, var %
3. Markdown: MD $, MD % of sales
4. 2nd GP $: LY, TY, var, var %, GP % TY, GP % LY
5. SOH at cost: LY, TY, var
6. SOH units: LY, TY, var

### Definitions

- Week = the week just finished. HTD = half (season) to date. LY / Comp LY = same period last year. SOH is always the closing position.
- Sell-thru = sales units ÷ (sales units + closing SOH units) for the chosen period.
- Var % = (TY − LY) ÷ |LY|, blank when LY is zero.
- MD % = MD $ ÷ sales $ for the same period.
- GP % = 2nd GP $ ÷ sales $ for the same period.
- SOH at cost = `SOH WAC $`. SOH $ at retail appears only on the Top 100 styles page, straight from the style extract.
- HTD and stock dollar values are stored to the whole dollar.
- The Top 100 page uses the style extract, which has no location, so store filters are disabled there.
