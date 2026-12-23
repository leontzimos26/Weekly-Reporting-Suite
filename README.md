# Weekly Reporting Suite

## Weekly trading dashboard

`dashboard/` builds a single, self-contained HTML dashboard from the weekly extracts.
All aggregation and ratio maths run in the browser, so every filter combination
recalculates on the spot. The built file opens offline in any current browser.

### Build

```bash
pip install pandas numpy python-calamine cryptography
python dashboard/build_dashboard.py \
  --location "LOCATION INFO.xlsx" \
  --style "STYLE INFO.xlsx" \
  --class-index "Class Group Index.xlsx" \
  --store-index "Store Index.xlsx" \
  --season "Summer 26" --week "Week 6" \
  --out weekly_dashboard.html
```

`--season` and `--week` are shown in the dashboard header and on exports.

**Password.** Set `DASHBOARD_PASSWORD` (or pass `--password`) to encrypt all of the data in the
file with AES-256-GCM, using a key derived from the password (PBKDF2-SHA256). The page then asks
for the password before it shows anything, and the numbers can't be read from the file without it.
Keep the password out of this repository.

**Upload layouts (BigQuery plan).** Each weekly upload is one BigQuery view at the same grain as today's file, with
the headings on row 1 and only the columns the build reads (the Data refresh page's "Download template" gives each one):
location sales and stock (location x class group x brand x product type x clearance cycle, IDs only), style sales and stock (style
colour, national, read by heading: Class Group ID, Brand, Supplier, Clearance Cycle, Style Colour, Style Colour
description, ...), ASR Sku list detail (one row per SKU, national, with its style colour, quintile and names; the older ASR OOS
layouts, by style or style colour and location, still build), OOS by location (no names), MFP (Week, Class
Group ID, Regular or clearance, then the measures, one value per cell), customer spend, promo (13 columns) and aged
health (Class Group plus ten measures; the variances and stock are worked out by the dashboard). Names, regions and the
merchandise hierarchy come from the Class Group Index and Store Index; descriptions on the ASR tab come from the style
data. The older cube export layouts (title rows, names beside the IDs) still build, and the page checks a dropped file
against whichever layout it is in. The Store Index can be the current ten columns or the plan's eight (Location ID,
Location name, Store type, Region ID, Region, Store cluster, Fulfilment type, David Jones index).

**Clearance cycle.** The location upload carries a Clearance Cycle column in place of NCV ID: "No Clearance Cycle" is
full price, and every other cycle is clearance, named by its colour (the part after the dash of an "NCV OCT 2026-Orange"
style value); a blank cycle is clearance too, shown as "(blank)". Older files with NCV ID still build ("No NCV" = full
price). The style data reads its Clearance Cycle the same way. Pages, filters and columns say "Clearance cycle" (the
Clearance cycle colour page, the Clearance cycle colour and Clearance cycle filters); full price shows as "No clearance cycle".

**Style colour or SKU.** The style data and the ASR file key on a "Style Colour" or "SKU" column (Cosmetics, Hardgoods and
Marketplace & Services are by SKU), or an older "Style" column. The cube exports with headings on row 3 are read by position,
whatever their columns are headed. A file can have both columns, with each row filled in one of them: SKU joins to Style
Colour, and SKU description to Style Colour description, so Apparel and the SKU departments sit in one style table.
In the style upload, "# Weeks Ranged" comes right after "Replenishment Ind"; the Newness tab reads it.

**GM Departments.** The level above TPC: Cosmetics (B15), Apparel (B20, B25, B30, B40, B45), Hardgoods (B50, B55) and
Marketplace & Services (B75, B76 Services, B77, B78), from the class group's TPC code. An optional "GM Department" column in the Class
Group Index overrides it; TPCs not listed are "Unmapped". GM Department is a filter, a "Rows by" view on Merchandise,
Category report, WSSI, Swing, Forward look and Aged health, a subtotal level above TPC once the data holds more than one
department, and rows in the email's total table. Promotions keep every TPC above plus the B70 apparel concessions and
cross-company offers. Cosmetics, Hardgoods and Marketplace & Services are by SKU: on the style pages (Top 100, Newness,
ASR) the style column reads "Style colour" for Apparel only, "SKU" when only the other departments are in the filters,
and "Style colour / SKU" for a mix.

**Style colour.** The style info and ASR exports can carry **Style Colour** in place of Style
(same position: code then description). The build picks it up from the heading, joins the two files on
it, and the style pages show style colours: "Top 100 style colours", a "Style colour" column and "New
style colours" on Newness. Codes can be numbers or text; both files must use the same codes.

**Style data on demand.** `--style-out styles.bin` writes the style data (used only by Top 100 styles,
Top 10 and Newness, about a third of the data) to its own file next to the page instead of inside it.
The page fetches it the first time one of those tabs is opened, so the first load is smaller. With a
password the file is encrypted with the same key. The Netlify build does this; a file opened straight
from disk should be built without it (the browser can't fetch a neighbouring file from `file://`).
The numbers are packed as whole numbers in byte planes (zigzag for negatives) before gzip, which
compresses tighter than JSON and loses nothing.

The source data and the built HTML are git-ignored because they hold trading data
and this repository is public.

### Picking TPCs when it opens

Each time the dashboard opens (after the password) it asks which TPCs to view. Tick any mix, a whole GM Department,
or Select all; the last choice is ticked to start with. Only the location rows of the TPCs ticked are kept in the
page, and the class group levels outside them drop out of every page, filter list and export (the export's filter
line names the TPCs loaded). The TPCs button at the top changes the choice without reloading. A link can skip the
question: `?tpc=all`, or TPC codes such as `?tpc=B20,B30`. The file still downloads whole: the choice saves the
work in the browser, not the download.

### Pages

| Page | Rows by |
| --- | --- |
| Executive summary | Highlights, trade alerts (see below), margin and stock alerts, and top / bottom 5 locations, product types and brands. Filters: TPC, category, merchandise mix |
| Merchandise KPI check | The monthly Total Merchandise sheet: MTD, YTD and FY target by stream (MEB, NB, Concession) for sales, GP2, markdowns, closing stock, intake, stock health, stream mix and channel mix, from the MFP (Actual = working plan, Budget = BD, Forecast = CP). **Month** picks an earlier month of the year. Stockturn (cost of sales) and GMROI (2nd GP) are over the average weekly closing stock at cost of a rolling 52 weeks: this year to date plus the rest of last year; MEB and NB only. Online is each class group's online share in the location data (latest week and half to date only) applied to its MFP sales. A figure the uploads don't hold (online budget, budget and LY rolling 52 weeks, a full year from a part-year MFP) shows as a highlighted "No data" cell and is listed under the tables with what would fill it. TPCs whose MFP sales are over 2% different from the location data are named at the top. Below, **Top 10 brands** for the TPC picked: MEBs, National Brands and Concessions, half to date (the year to date in the first half), from the location data |
| Newness | The Brand report (this year only) for new styles: 4 Weeks New (ranged 1–4 weeks) or 8 Weeks New (1–8 weeks), from the `# of wks ranged` column of the style info export. Rows by brand, product type or class group; new styles, % of sales and % of SOH cost against every style in the row, ASP $ inc GST and online mix. "Show styles" lists each row's new styles underneath (their % of sales and % of SOH cost are against every style in that row). National (the style extract has no location). Shows a note until the export has the column |
| Product type | Product type, with aged stock over 6 months at cost and its % of SOH cost |
| Brand | Brand, with aged stock over 6 months at cost and its % of SOH cost |
| Clearance cycle colour | Full price (no clearance cycle) vs clearance (clearance cycle colours), by colour or full cycle. This year only, with aged stock |
| Location | Location subtotalled by store type (B&M etc.) then region; by region; or stores listed under cluster, store type, DJ index or fulfilment type. Fulfilment type adds fulfilment units (demand − sales) and % of demand, ranked by fulfilment units |
| Merchandise | Class group subtotalled by TPC, merchandise mix and category; or TPC, major category, category, merchandise mix |
| Top 10 styles (hidden for now; set `hidden: false` on the page in `template.html` to switch it back on) | Cards for the top 10 styles with a "Find on Myer" link (myer.com.au search on the style code) and, when a SerpApi key is set, the first Google Images result for Myer + style code + supplier colour |
| ASR | **Overview** (from the OOS file, `--oos-loc`): in stock % vs LY by quintile, region, category and supplier, region only (no store list). Regions are built from the MYER OOS LOCATION file: its locations are summed to their Store Index region (warehouses as one "Warehouses" line), with LY. A file with a `Region` column instead of locations also builds; a national file takes regions from the ASR file (no LY). Automatic replenishment from the ASR OOS extract (`--asr "ASR Sku list detail.xlsx"`): OOS % (OOS count ÷ sku/loc count) and weeks cover (SOH units ÷ (next 13 wk forecast ÷ 13)) by quintile, category and store, plus style opportunities and overages bridged to the style data (sell rate = higher of STD and last 4 weeks average). **Cover scenario** adds days of cover to chosen quintiles, regions and stores on every style × store × SKU quintile row of the ASR file: daily rate = next 13 wk forecast ÷ 91, position = SOH + in transit (optionally + allocated + on order, negative SOH as 0), extra units = units needed at the current target + extra days − units needed at the current target (each floored at 0), at the style's unit cost (style data SOH WAC $ ÷ SOH units). Shows extra SOH @ cost and the full top-up to the new target, by quintile, region, store, category and style, with a style × store export |
| Swing report risk | Below the swing table: last 4 weeks trend vs LY applied to the next 4 weeks and BTA, the gap to plan, and stock cover on the next 4 weeks plan, with at-risk and upside lists (thresholds stated on the page) |
| Promotions | From the promotional activity sheet (`--promo "Promo.xlsx"`, every TPC with a GM Department plus apparel concessions): offers live in a chosen week vs the same week LY, days on offer by business or TPC with risk flags (off offer vs LY, fewer days, not approved), the live offer list, and effectiveness of completed weeks (promo days and depth vs LY against MFP sales vs LY, by week, TPC and campaign) |
| Consumer Spend | From the Customer Spend Report (`--cs "Customer Spend Report.xlsx"`, day x class group, and brand when it has a Parent Brand column after Weekday): customer spend, B&M and online spend, each TY, LY, var $ and var %. Three views: **Week / Event view** (below), **Days out** (further below) and **Merchandise view**, which sums the same measures over the season to date, one week, any days of that week ticked together (shown once a week is picked, for the current or any earlier week; each day beside its LY day), or a campaign / event (the same days and LY alignment as the Week / Event view) and breaks them down by GM Department > Remit > TPC > merchandise mix > category > class group > brand. A remit with the same name as its GM Department is not repeated as its own line: its TPCs sit straight under the GM Department. Remit needs the Class Group Index's Remit column (the level is greyed out without it). Each level switches on or off in any mix; the levels on nest in that order, the innermost as rows and the rest as subtotals. Brands follow the Merchandise tab: brands sharing a first word within a class group are merged, and a class group with one brand shows as the class group. Without a Parent Brand column the brand level is off (the upload check warns but the rebuild still runs). Week / Event view: The latest date in the file is the as-at day and its season runs from week 1 (the Week column of that day); the half-year labels are not used. Weeks run Sunday to Saturday. LY is the same retail week and weekday of the season before (Wk 13 Monday vs Wk 13 Monday LY). The default shows season to date, the latest week open with its days and the earlier weeks collapsed, newest first. Picking one promotional campaign (from the promo sheet) shows the days any of its offers run, against LY's run of the same campaign aligned weekday to weekday from each run's start, with the shift explained. A campaign can be narrowed to one of its events (from the event description), named with the retail week its offer started ("Wk 15 · 3-Day Offers") and compared with LY's run of the same event starting nearest that week; a chosen event is subtotalled as one event across every week it runs in. Every day either run had an offer shows both years' spend for the same matched day; days with no offer LY (incremental TY days) or no offer TY are highlighted on the date, and the totals split into LFL days, incremental TY days and LY-only days. Days out: pick a date (Christmas Day, Christmas Eve, Boxing Day, Black Friday, Mother's Day, Father's Day, Valentine's Day, or any date typed in) and see spend in 7-day slots counting back from it (4 weeks out … 1 week out, then the day itself) or, with Days forward, the day and 1, 2, 3… weeks after; 1 to 12 weeks. Each day sits beside its like-for-like day LY: the same date LY (25 Dec vs 25 Dec), the same event LY for a moving event (Black Friday LY), or switched to the same retail week and weekday LY. Days with no TY data yet show LY only; subtotals compare only the days TY has data for (LFL to date), with LY for the whole window and LY still to come shown above. Below it, the Merchandise view's breakdown (same levels and toggles) over the same TY and LY days, for the whole window or one slot. The class group filters apply |
| Marketing calendar | Every promotion in the promo sheet as a calendar: days down the page (Sunday to Saturday weeks), TPCs across (plus cross-company), one bar per event (from the promo sheet's event description, e.g. Black Friday · MYER one Exclusive 1-Day Beauty Offers) headed by its overall campaign, spanning the days its offers run, shaded by its deepest % off and labelled with the campaign, offer count and headline offer. A **By TPC / Total company** toggle puts every TPC in view (and cross-company) in one Total company column instead: an event run by several TPCs becomes one bar from its first to its last day in any of them, and its offers table names each offer's TPC; the GM Department and TPC filters, and the TPCs picked when the dashboard opens, still decide which TPCs go in. Click a bar for its offers; click a TPC to see it by business (the promo sheet's level below TPC), then a business to see only its offers beside the TPC-wide ones (consumer spend stays at TPC level). Season-long programmes (Always On, Impulse Fixture, End Cap, Instore Tactical and the like) are hidden unless ticked. A **Summer / Winter** toggle picks the half of the financial year (Summer late July to January, Winter February to July; from the promo sheet's season codes, SH27 = Summer FY27, WH26 = Winter FY26, or the season dates); TY is that half this financial year and LY the same half last financial year (Summer 27 vs Summer 26, Winter 27 vs Winter 26). It opens on the season today (Melbourne / Sydney date) falls in. A TY season with no offers in the sheet yet is laid out from its dates (Winter = Summer + 26 weeks) so LY still lines up. The build keeps every season of this financial year and last; the Promotions page compares the latest season with the same half LY. Each bar lists as many of its offers as fit, deepest first, and hovering a bar lists every offer loaded for it. Show TY, LY, or TY vs LY side by side (LY on the same retail week and weekday); the day the data runs to is marked with a teal line, and today (the viewer's Melbourne date, so it moves on by itself each day) with a single semi-transparent red line across the page. Bar colour is the event type, in pastel tones: black for Black Friday / Black November / Cyber, red for Wardrobe Wins and Brands We Love, lilac for Super Weekend, green for Christmas and gifting, yellow for Mid Season and Stocktake Sales, and blue/teal for everything else. Within each colour the tone is the deepest % off (light under 30%, mid 30–49%, deep 50%+). Badges on each bar give its offer count, M-One when any offer reads MYER one, and the range of % off across its offers (one figure when they match); the export has lowest and deepest % off; LY bars are hatched. When the Customer Spend Report is loaded, a Consumer spend strip beside the days shows spend and % vs LY by day (week totals on the Sunday hover), opening to B&M, online $ and online as a % of consumer spend. In TY vs LY, the TY spend strip and TY columns come first, then the LY spend strip and LY columns; one button opens both strips, and the days stay pinned on the left. The Class group filter is not offered on this tab, since the promo file has no class groups |
| Aged health | Aged stock over 6 months at cost (LY, TY, var), aged mix % of stock, and the full price / clearance split, by category, class group, TPC or merch mix (`--aged "Aged Health.xlsx"`) |
| Category report | MFP: Sales, markdown %, deals, 2nd GP, GP %, intake and stock, columns LY / BD / CP / TY with $ and % variance to the chosen basis. Week, MTD, STD or YTD; total, regular or clearance; rows by category, class group, TPC or merch mix. Also sales units, stock units and 13-week forward cover, as on the WSSI |
| WSSI | The same MFP columns, one row per week with month and season subtotals; weeks up to the as-at week are shaded as actualised. Sales units (after Sales $) and stock units (after stock at cost), TY and LY, from the MFP's optional `Sls U` and `CSOH U` columns; then forward cover (13 wks), LY and TY: closing stock at cost ÷ average weekly sales at cost over the next 13 weeks, with LY sales at cost for weeks past the end of the MFP. Sales at cost is the MFP's `Sls C` where the upload has it, else sales − (2nd GP − deals). Wholesale ASP $ inc GST (LY and TY, sales $ ÷ sales units × 1.1, MEBs and National Brand class groups only, so no concessions) sits after Sell Thru %, with a Show / Hide toggle; it needs `Sls U` |
| Swing report | Sales for the last 4 weeks and STD against the next 4 weeks and BTA (rest of the season), with the swing in variance %, the BTA sales risk at the STD run rate, and the swing by quarter for quarters not yet started (like for like, Winter week 27 left out) |
| Top 100 styles | Top 50 to 2000 styles, with each style's Replen Ind (`Replenishment Ind`) and Replen quintile (A–E-Replen from `Replen-Quintile`), each also a filter on this page only (the table draws 200 rows at a time; copy and export take them all), ranked by sales $, units or 2nd GP $ for the chosen period, or by SOH units, SOH cost or aged stock cost (styles that hold stock but did not sell are included). Sales units with online units and online mix % (week only), LY and var %; sales $ vs LY; SOH units vs LY; aged stock over 6 months at cost and its % of SOH cost; OOS % from the ASR extract where the style is on it |

Filters across the top of every page: GM Department, TPC, major category, category, class group,
merchandise mix and remit (Class Group Index); region, store type, store cluster, fulfilment type,
David Jones index and location (Store Index); brand, product type, clearance cycle colour and clearance cycle.
Merchandise and store filters cascade, so picking a TPC narrows the category lists.

Remit is read from an optional column headed "Remit" in the Class Group Index (any position after the
first nine columns). Class groups with a blank remit, or every class group when the file has no Remit column,
show as "Unmapped". Remit is a filter, a "Rows by" view on Merchandise, Category report, Swing report and
Aged health, a "Remit, then ..." view on Brand, Product type and Clearance cycle colour (rows subtotalled by remit), a Remit
filter on the Executive summary, a column in Top 100 styles, and a column in the MFP and aged health bridge downloads.

### Column order (Product type, Brand, Clearance cycle colour, Location, Merchandise)

A Week / HTD switch on every page sets the period for the sales, markdown and GP columns.
Hide LY removes the last-year columns. Subtotals / Flat switches subtotal rows on the Location,
Merchandise and Clearance cycle colour pages; click a subtotal row to collapse it.

1. Sales units: LY, sell-thru LY, TY, sell-thru TY, var, var %
2. Sales $: LY, TY, var, var %
3. Markdown: MD % TY, MD % LY
4. 2nd GP $: LY, TY, var, var %, GP % TY, GP % LY
5. SOH at cost: LY, TY, var, var %
6. SOH units: LY, TY, var, var %

### Definitions

All source data is ex GST. GST (× 1.1) is added only to ASP $ inc GST (Merchandise, Newness, WSSI) and Current RRP $ (Top styles).

- Week = the week just finished. HTD = half (season) to date. LY / Comp LY = same period last year. SOH is always the closing position.
- Sell-thru = sales units ÷ (sales units + closing SOH units) for the chosen period, using wholesale class groups only
  (MEBs and National Brand). Concessions have no stock data and never feed a quoted sell-thru.
- Var % = (TY − LY) ÷ |LY|, blank when LY is zero.
- MD % = MD $ ÷ sales $ for the same period (TY and LY).
- GP % = 2nd GP $ ÷ sales $ for the same period.
- SOH at cost = `SOH WAC $`. SOH $ at retail appears only on the Top 100 styles page, straight from the style extract.
- HTD and stock dollar values are stored to the whole dollar.
- Clearance cycle: "No Clearance Cycle" = full price; every other cycle (and a blank one) = clearance, each colour a clearance cycle.
- Aged stock = `Aged >6Mth SOH WAC $` from the style extract, national only: by brand, product type and clearance cycle colour, and per style on Top 100. Aged % = aged ÷ `SOH WAC $`.
- Top 100 OOS % = `OOS Count` ÷ `Sku/Loc Count` for the style across all quintiles in the ASR extract. Online units come from `Online Sales Un`, which the style extract has for the week only.
- The Top 100 page uses the style extract, which has no location, so store and clearance cycle filters are hidden there.

### Export

Merchandise (class group view), Product type and Brand have a toggle that lists brands (or product types, on the Brand page) under each row with more than one. Location, Brand, Clearance cycle colour and Product type carry a stock-to-sales block: % of stock (SOH cost), % of sales $, alignment (pts) and an index.

Dollar values default to $000 (whole thousands) on every page except style-level data; the $ / $000 toggle switches back.

The **executive email** ("MYER Department Store Weekly Dashboard", with a "Total MYER" table) covers topline performance to forecast with one comment per TPC, an aged inventory aside, top 10 product types and brands (with MD % LY and sell-thru LY), clearance cycle, regions, and the DJs combat plan (stores flagged `2026 Closure` in the Store Index's David Jones Index vs all B&M stores, plus the categories beating their national trend there season to date). At total level the topline is one Sales and GP table, TY plus the variance $ and % to LY, CP and budget, with rows in this order and no subtotals: Total apparel, National Brands, MEBs, Concessions, the remits (once the Class Group Index has a Remit column), then the TPCs; its commentary covers the mixes and remits too. The executive summary headlines and the email add a remit performance line vs LY and vs the forecast or budget picked on the summary.

Every page has **Export to Excel** (a real .xlsx workbook of the page as filtered, built in the
browser with no library: true number formats, column widths, subtotal shading, frozen headers, with group headers merged and centred) and **Print / PDF** (landscape print layout; pick
"Save as PDF" in the print dialog). Both work from the HTML file or a hosted copy; the claude.ai
preview blocks downloads and printing.

The Myer Group logo is in `dashboard/assets/` and is embedded into the built page.

### MFP pages

Pass `--mfp "MFP Upload.xlsx" --mfp-index "Index MFP.xlsx"`. The as-at week comes from `--season` and `--week`
(e.g. `--season Summer --week "Week 18"` → `SH27 Wk18`) or `--mfp-asat`, so STD, MTD, YTD, the next 4 weeks, BTA
and the WSSI shading move with each refresh. TY is the working plan (actuals to the as-at week, forecast after),
BD is budget and CP is the current plan (latest forecast). Class groups missing from the Class Group Index get an
inferred hierarchy (TPC from the nearest class group ID, merch mix from the name prefix); `--mfp-bridge-out` writes
the bridge used (to map a class group, add it to the Class Group Index).

**Trade alerts** (Executive summary). Each category, class group, brand, product type and store is compared with topline,
measured against how far its peers normally spread, so the threshold moves with the week instead of a fixed %.
- **Score:** (the item's sales vs LY % − topline's vs LY %) ÷ spread. The spread is the median absolute deviation × 1.4826
  of its peers' growth, so one outlier can't inflate it. Class groups are scored against class groups, and brands against
  the brands in their category. Topline is the current selection's total.
- **Red:** a score of -2 or lower, or -1.5 or lower in 2 of the last 3 weeks. **Green** is the reverse. Both need a $ gap to
  topline (gap × LY sales) of $10,000 or more for the week; season to date uses $10,000 a week.
- **Shown on each alert:** sales vs forecast (CP, for categories and class groups in the MFP) and vs LY. Topline and the score only
  choose and rank the alerts, so they are not shown. Each figure is green or red by its own result, so one alert can show both.
  The red alerts are listed as "Trading behind" (behind forecast or LY) and the green as "Trading ahead" (ahead of one of them).
- **Order:** largest $ gap to topline first, top 10 of each on the page and all of them in the export.
- **Weekly history:** the 2 of 3 weeks check is for the week view, and uses the MFP's weeks, so it covers only the categories and class groups in the MFP.
  Brands, product types and stores use the -2 / +2 score alone.
- **Few peers:** a group with under 8 peers (sales LY over the floor) uses the spread of its whole level, then of the whole business.
- **Left out:** new ranges and range exits, where one year's sales are 5% or less of the other's.
- A category, class group and brand that are the same sales (within 10%) are one alert.

**Forward look** (MFP and ASR). For each category, or other MFP view, the page projects stock at cost week by week
over the next 4 or 6 weeks.
- **Projection:** each week's stock is the current closing stock, plus the working plan's intake, less cost of sales
  at the current trend. That cost of sales is LY's for the week (sales − (2nd GP − deals), since deals sit inside 2nd GP) times the sales trend vs LY
  over the same number of past weeks as the look-ahead (last 6 weeks for the 6-week view, last 4 for the 4-week view),
  capped between -70% and +100%.
- **Cover:** stock at cost divided by the average weekly cost of sales over the next 13 weeks (or as many as the MFP
  holds). Cover now uses this week's stock and weeks 1 to 13; projected cover uses the stock at the end of the horizon
  and the 13 weeks after it. Plan cover does the same with the working plan. Projected cover is set against a target
  band, 6 to 16 weeks by default, which you can change on the page.
- **Flags:** rows are flagged as heading for a stock-out, below the band or overstocked. A row is only flagged when its
  sales or its stock is at least $20,000.
- **Left out:** concession class groups, which hold no stock, and any row with no forward sales (none planned and
  none at trend over the horizon), on the page and in the export.
- **Also shown:** plan stock and plan cover from the working plan, and ASR replenishment cover (units on hand plus in
  transit, over the weekly replenishment forecast).
- **Executive summary:** the Headlines include a one-line forward look by category.

### Data refresh on Netlify

The live site rebuilds itself from the dashboard's **Data refresh** page (password-protected builds only).

- The page uploads each file in 4 MB chunks to `netlify/functions/refresh.mts`, which stores them in the
  private Netlify Blobs store `refresh-data`. Nothing changes until the upload is committed.
- Commit records the season and week, then calls the build hook in `REFRESH_BUILD_HOOK`. In production,
  it explicitly targets `main` instead of relying on the hook's default branch.
- The build runs `netlify/plugins/refresh-data` (pulls the files into `.refresh-data/`), then
  `dashboard/netlify_build.py`, which publishes the encrypted page to `site/`. It refuses to publish
  without `DASHBOARD_PASSWORD`.
- The weekly files are the location and style extracts, MFP Upload, Aged Health, ASR Sku list detail, Promo and the
  Customer Spend Report (saved as `Customer Spend Report.xlsx`; the "Consumer Spend for Dashboard" cube export: checked for its
  Day, Class Group, Week, Customer Spend $, Customer Spend $ POS (B&M) and Customer Spend $ ORDERS (online) headings on
  row 1, with the class group name in the unheaded column after Class Group; the older B&M / Online Spend headings still
  work; warned when the optional Parent Brand column, after Weekday, is missing).
- **Index files are optional.** A rebuild never waits for the Class Group Index, Store Index or Index MFP: it uses
  the last upload, else the copy the live build used, else builds without it (class groups or locations show as
  Unmapped, and the MFP pages wait for Index MFP).
- **Deleting uploads.** Each saved upload has a Delete button (click twice); a report saved in several files lists
  each file with its own Delete, plus one for the whole report. Deleting changes nothing live until the next rebuild,
  and a rebuild waits until every required file is uploaded again (optional files can just go). Files dropped but not
  yet uploaded have a Remove button. Uploads that stopped part-way are counted, with a button to delete them.
- **A report in several files.** A weekly report too big for one export can be dropped as several files at once (up
  to 20; the index files stay one file). Each part is checked, the parts must share one layout (the same headings on
  the same row), and they upload as one report. The refresh function keeps the parts in order (`more` on the
  manifest entry), the plugin writes them as `<name>.xlsx`, `<name> (2).xlsx`, ..., and the build joins them
  (`dashboard/books.py`): later parts' title and heading rows are skipped and rows repeated across parts (an overlap
  where the export was split) are dropped. On the command line, give a report's files one after another
  (`--location "LOCATION INFO (1).xlsx" "LOCATION INFO (2).xlsx"`).
- **Downloading the latest data.** Each weekly file has a Download latest data button (and there's one for all of them).
  A report saved as one file downloads as it was uploaded. For a report in several files, the build also writes the
  joined table (`write_joined` in `dashboard/books.py`: headings once, repeated rows dropped, the report's own layout)
  and keeps it with the deploy, so it's ready once a rebuild with those files is live. Until then, or if the build couldn't join them (the card says
  why), the button downloads the files as they were uploaded. Files come down in 4 MB parts.
  Anyone with the dashboard password can download them.
- **Upload checks.** Each dropped file is read in the browser before anything uploads, using the rules the build
  publishes (`upload_rules()` in `build_dashboard.py`). The page streams the zip and reads only what it needs.
  - **Fail, which blocks the rebuild:**
    - The file isn't a readable .xlsx.
    - A sheet the build reads by name is missing.
    - A heading read by name is missing, or differs only by spaces or capitals.
    - The headings are on the wrong row.
    - There are too few columns for a file read by position.
    - There is no data.
    - The same file was dropped in two places.
  - **Warning, which doesn't block:**
    - The row count is far from the last upload. Before row counts were stored, the file size is compared instead.
    - The file name's week isn't the week picked.
    - A weekly file was saved days before the others.
    - Location or class group IDs in the location file aren't in the Store or Class Group Index.
    - A new index drops IDs that are mapped now.
- Index files can be downloaded from the page, edited and uploaded again. The MFP and aged health class
  group bridges from each build are downloadable too.

Netlify environment variables (scopes: builds and functions): `DASHBOARD_PASSWORD` (secret) and
`REFRESH_BUILD_HOOK`. The repository must be linked to the Netlify site for the build hook to work.

### Tests

`bash tests/run.sh` (or `npm test`) builds the dashboard from synthetic data made by
`tests/make_fixtures.py` (random, seeded, shaped like the real extracts), then runs:

- `tests/dashboard.test.mjs` (Playwright):
  - every tab renders with no script errors or NaN values;
  - the toggles and the stock to sales columns work;
  - the Excel exports are valid workbooks;
  - the executive email has its sections in the agreed order;
  - the password gate and the Data refresh tab work.
- `tests/refresh-function.test.mjs`: checks the upload API against a local Blobs server. It covers auth, validation, commit with the build hook, chunk checks and index downloads.

GitHub Actions runs them on every pull request and on every push to `main`.
