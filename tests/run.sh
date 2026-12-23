#!/usr/bin/env bash
# Builds the dashboard from synthetic data and runs the browser and refresh-function tests.
# Usage: bash tests/run.sh   (needs: pip install -r requirements.txt; npm ci; a Playwright Chromium)
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m unittest discover -s tests -p 'test_*.py'
export OUT=tests/out
F=$OUT/fixtures
rm -rf "$OUT"; mkdir -p "$OUT"
python3 tests/make_fixtures.py "$F"
ARGS=(--location "$F/LOCATION INFO.xlsx" --style "$F/STYLE INFO.xlsx" --class-index "$F/Class Group Index.xlsx" --store-index "$F/Store Index.xlsx"
      --season Summer --week "Week 18" --mfp "$F/MFP Upload.xlsx" --mfp-index "$F/Index MFP.xlsx" --mfp-bridge-out "$OUT/mfp_bridge.xlsx"
      --aged "$F/Aged Health.xlsx" --aged-bridge-out "$OUT/aged_bridge.xlsx" --asr "$F/ASR OOS.xlsx" --oos-loc "$F/MYER OOS LOCATION.xlsx" --promo "$F/Promo.xlsx" --cs "$F/Customer Spend Report.xlsx")
python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/plain.html"
DASHBOARD_PASSWORD=test-password python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/locked.html"
# an MFP with every week of the year (Merchandise KPI check: full year target, rolling 52 weeks)
YR_ARGS=("${ARGS[@]}"); for i in "${!YR_ARGS[@]}"; do case "${YR_ARGS[$i]}" in "$F/MFP Upload.xlsx") YR_ARGS[$i]="$F/MFP Upload year.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${YR_ARGS[@]}" --out "$OUT/kpi.html"
# style colour level exports (heading "Style Colour", text codes)
mkdir -p "$OUT/sc"; python3 tests/style_colour_fixtures.py "$F" "$OUT/sc"
SC_ARGS=("${ARGS[@]}"); for i in "${!SC_ARGS[@]}"; do case "${SC_ARGS[$i]}" in "$F/STYLE INFO.xlsx") SC_ARGS[$i]="$OUT/sc/STYLE INFO.xlsx";; "$F/ASR OOS.xlsx") SC_ARGS[$i]="$OUT/sc/ASR OOS.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${SC_ARGS[@]}" --out "$OUT/stylecolour.html"
# ASR Sku list detail: one row per SKU, national
SK_ARGS=("${SC_ARGS[@]}"); for i in "${!SK_ARGS[@]}"; do case "${SK_ARGS[$i]}" in "$OUT/sc/ASR OOS.xlsx") SK_ARGS[$i]="$OUT/sc/ASR Sku list detail.xlsx";; esac; done
DASHBOARD_PASSWORD=test-password python3 dashboard/build_dashboard.py "${SK_ARGS[@]}" --out "$OUT/skulist.html"
# a style colour ASR file against style-level style data (the ASR figures sum to the style number)
MX_ARGS=("${ARGS[@]}"); for i in "${!MX_ARGS[@]}"; do case "${MX_ARGS[$i]}" in "$F/ASR OOS.xlsx") MX_ARGS[$i]="$OUT/sc/ASR OOS.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${MX_ARGS[@]}" --out "$OUT/mixed-asr.html"
# and the reverse: style colour style data against a style-level ASR file (each colour gets its style's OOS %)
RV_ARGS=("${ARGS[@]}"); for i in "${!RV_ARGS[@]}"; do case "${RV_ARGS[$i]}" in "$F/STYLE INFO.xlsx") RV_ARGS[$i]="$OUT/sc/STYLE INFO.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${RV_ARGS[@]}" --out "$OUT/reverse-asr.html"
# no OOS location file at all (the ASR file alone, as before it existed)
NO_ARGS=(); skip=0; for a in "${ARGS[@]}"; do if [ $skip = 1 ]; then skip=0; continue; fi; if [ "$a" = "--oos-loc" ]; then skip=1; continue; fi; NO_ARGS+=("$a"); done
python3 dashboard/build_dashboard.py "${NO_ARGS[@]}" --out "$OUT/no-oos-loc.html"
# national OOS file (no locations): stores and regions come from the ASR style file
NA_ARGS=("${ARGS[@]}"); for i in "${!NA_ARGS[@]}"; do case "${NA_ARGS[$i]}" in "$F/MYER OOS LOCATION.xlsx") NA_ARGS[$i]="$OUT/sc/MYER OOS Data.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${NA_ARGS[@]}" --out "$OUT/national.html"
# OOS file by region (no locations): the ASR Overview by region, with LY
RG_ARGS=("${ARGS[@]}"); for i in "${!RG_ARGS[@]}"; do case "${RG_ARGS[$i]}" in "$F/MYER OOS LOCATION.xlsx") RG_ARGS[$i]="$OUT/sc/MYER OOS Region.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${RG_ARGS[@]}" --out "$OUT/region.html"
# no index files at all (they're optional): class groups and locations show as Unmapped
python3 dashboard/build_dashboard.py --location "$F/LOCATION INFO.xlsx" --style "$F/STYLE INFO.xlsx" --season Summer --week "Week 18" \
  --mfp "$F/MFP Upload.xlsx" --asr "$F/ASR OOS.xlsx" --oos-loc "$F/MYER OOS LOCATION.xlsx" --promo "$F/Promo.xlsx" --cs "$F/Customer Spend Report.xlsx" \
  --aged "$F/Aged Health.xlsx" --out "$OUT/no-index.html"
# BigQuery view layouts (the plan): headings on row 1, IDs only, style colour keys, new TPCs and GM Departments
mkdir -p "$OUT/plan"; python3 tests/plan_fixtures.py "$F" "$OUT/plan"
P=$OUT/plan
python3 dashboard/build_dashboard.py --location "$P/LOCATION INFO.xlsx" --style "$P/STYLE INFO.xlsx" --class-index "$P/Class Group Index.xlsx" --store-index "$P/Store Index.xlsx" \
  --season Summer --week "Week 18" --mfp "$P/MFP Upload.xlsx" --mfp-index "$F/Index MFP.xlsx" --mfp-bridge-out "$OUT/plan_mfp_bridge.xlsx" \
  --aged "$P/Aged Health.xlsx" --aged-bridge-out "$OUT/plan_aged_bridge.xlsx" --asr "$P/ASR OOS.xlsx" --oos-loc "$P/MYER OOS LOCATION.xlsx" --promo "$P/Promo.xlsx" --cs "$P/Customer Spend Report.xlsx" \
  --out "$OUT/plan.html"
# a report in several files (split in two, overlapping by a row): the same dashboard as from the whole files
S=$OUT/split; mkdir -p "$S"
python3 tests/split_fixtures.py "$S" 3 "$F/LOCATION INFO.xlsx" 2 "$F/MFP Upload.xlsx" 2 "$F/Aged Health.xlsx" 1 "$F/ASR OOS.xlsx" 1 "$P/STYLE INFO.xlsx" 1 "$F/Promo.xlsx" 1 "$F/MYER OOS LOCATION.xlsx"
W_ARGS=(--class-index "$F/Class Group Index.xlsx" --store-index "$F/Store Index.xlsx" --season Summer --week "Week 18" --mfp-index "$F/Index MFP.xlsx" --cs "$F/Customer Spend Report.xlsx")
python3 dashboard/build_dashboard.py "${W_ARGS[@]}" --location "$F/LOCATION INFO.xlsx" --style "$P/STYLE INFO.xlsx" --mfp "$F/MFP Upload.xlsx" --aged "$F/Aged Health.xlsx" \
  --asr "$F/ASR OOS.xlsx" --promo "$F/Promo.xlsx" --oos-loc "$F/MYER OOS LOCATION.xlsx" --out "$OUT/whole.html"
python3 dashboard/build_dashboard.py "${W_ARGS[@]}" --location "$S/LOCATION INFO (1).xlsx" "$S/LOCATION INFO (2).xlsx" --style "$S/STYLE INFO (1).xlsx" "$S/STYLE INFO (2).xlsx" \
  --mfp "$S/MFP Upload (1).xlsx" "$S/MFP Upload (2).xlsx" --aged "$S/Aged Health (1).xlsx" "$S/Aged Health (2).xlsx" --asr "$S/ASR OOS (1).xlsx" "$S/ASR OOS (2).xlsx" \
  --promo "$S/Promo (1).xlsx" "$S/Promo (2).xlsx" --oos-loc "$S/MYER OOS LOCATION (1).xlsx" "$S/MYER OOS LOCATION (2).xlsx" --out "$OUT/split.html"
cmp "$OUT/whole.html" "$OUT/split.html" || { echo "a report built from split files differs from the whole files"; exit 1; }
# the joined tables the Data refresh page offers for download, uploaded again as single files: the same dashboard
J=$OUT/joined; mkdir -p "$J"
python3 - "$S" "$J" <<'PY'
import pathlib, sys
sys.path.insert(0, "dashboard")
from books import write_joined
for a in sorted(pathlib.Path(sys.argv[1]).glob("* (1).xlsx")):
    write_joined([a, a.with_name(a.name.replace("(1)", "(2)"))], pathlib.Path(sys.argv[2]) / a.name.replace(" (1)", ""))
PY
python3 dashboard/build_dashboard.py "${W_ARGS[@]}" --location "$J/LOCATION INFO.xlsx" --style "$J/STYLE INFO.xlsx" --mfp "$J/MFP Upload.xlsx" --aged "$J/Aged Health.xlsx" \
  --asr "$J/ASR OOS.xlsx" --promo "$J/Promo.xlsx" --oos-loc "$J/MYER OOS LOCATION.xlsx" --out "$OUT/joined.html"
cmp "$OUT/whole.html" "$OUT/joined.html" || { echo "a dashboard built from the joined tables differs from the whole files"; exit 1; }
# split builds: the style data in its own file, loaded when a style tab opens (as on Netlify)
mkdir -p "$OUT/split" "$OUT/split-locked"
python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/split/index.html" --style-out "$OUT/split/styles.bin"
DASHBOARD_PASSWORD=test-password python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/split-locked/index.html" --style-out "$OUT/split-locked/styles.bin"
node --test --test-concurrency=1 tests/trade_alerts.test.mjs tests/refresh-function.test.mjs tests/dashboard.test.mjs
