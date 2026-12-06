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
      --aged "$F/Aged Health.xlsx" --aged-bridge-out "$OUT/aged_bridge.xlsx" --asr "$F/ASR OOS.xlsx" --promo "$F/Promo.xlsx" --cs "$F/Customer Spend Report.xlsx")
python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/plain.html"
DASHBOARD_PASSWORD=test-password python3 dashboard/build_dashboard.py "${ARGS[@]}" --out "$OUT/locked.html"
node --test --test-concurrency=1 tests/refresh-function.test.mjs tests/dashboard.test.mjs
