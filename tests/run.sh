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
# style colour level exports (heading "Style Colour", text codes)
mkdir -p "$OUT/sc"; python3 tests/style_colour_fixtures.py "$F" "$OUT/sc"
SC_ARGS=("${ARGS[@]}"); for i in "${!SC_ARGS[@]}"; do case "${SC_ARGS[$i]}" in "$F/STYLE INFO.xlsx") SC_ARGS[$i]="$OUT/sc/STYLE INFO.xlsx";; "$F/ASR OOS.xlsx") SC_ARGS[$i]="$OUT/sc/ASR OOS.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${SC_ARGS[@]}" --out "$OUT/stylecolour.html"
# no OOS location file at all (the ASR file alone, as before it existed)
NO_ARGS=(); skip=0; for a in "${ARGS[@]}"; do if [ $skip = 1 ]; then skip=0; continue; fi; if [ "$a" = "--oos-loc" ]; then skip=1; continue; fi; NO_ARGS+=("$a"); done
python3 dashboard/build_dashboard.py "${NO_ARGS[@]}" --out "$OUT/no-oos-loc.html"
# national OOS file (no locations): stores and regions come from the ASR style file
NA_ARGS=("${ARGS[@]}"); for i in "${!NA_ARGS[@]}"; do case "${NA_ARGS[$i]}" in "$F/MYER OOS LOCATION.xlsx") NA_ARGS[$i]="$OUT/sc/MYER OOS Data.xlsx";; esac; done
python3 dashboard/build_dashboard.py "${NA_ARGS[@]}" --out "$OUT/national.html"
# BigQuery view layouts (the plan): headings on row 1, IDs only, style colour keys, new TPCs and GM Departments
mkdir -p "$OUT/plan"; python3 tests/plan_fixtures.py "$F" "$OUT/plan"
P=$OUT/plan
python3 dashboard/build_dashboard.py --location "$P/LOCATION INFO.xlsx" --style "$P/STYLE INFO.xlsx" --class-index "$P/Class Group Index.xlsx" --store-index "$P/Store Index.xlsx" \
  --season Summer --week "Week 18" --mfp "$P/MFP Upload.xlsx" --mfp-index "$F/Index MFP.xlsx" --mfp-bridge-out "$OUT/plan_mfp_bridge.xlsx" \
  --aged "$P/Aged Health.xlsx" --aged-bridge-out "$OUT/plan_aged_bridge.xlsx" --asr "$P/ASR OOS.xlsx" --oos-loc "$P/MYER OOS LOCATION.xlsx" --promo "$P/Promo.xlsx" --cs "$P/Customer Spend Report.xlsx" \
  --out "$OUT/plan.html"
# split builds: the style data in its own file, loaded when a style tab opens (as on Netlify)
mkdir -p "$OUT/split" "$OUT/split-locked"
python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/split/index.html" --style-out "$OUT/split/styles.bin"
DASHBOARD_PASSWORD=test-password python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/split-locked/index.html" --style-out "$OUT/split-locked/styles.bin"
node --test --test-concurrency=1 tests/refresh-function.test.mjs tests/dashboard.test.mjs
