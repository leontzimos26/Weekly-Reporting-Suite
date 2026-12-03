"""Netlify build: rebuild the dashboard from the files the refresh-data plugin pulled into .refresh-data/.

Writes site/index.html (always password-encrypted), site/build.json (which upload batch is live, for the
Data refresh page's progress bar) and the class group bridge workbooks as deploy-scoped blobs.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = ROOT / ".refresh-data"
SITE = ROOT / "site"
OUT_BLOBS = ROOT / ".netlify" / "blobs" / "deploy" / "refresh-out"


def main():
    if not os.environ.get("DASHBOARD_PASSWORD"):
        sys.exit("DASHBOARD_PASSWORD is not set in the Netlify environment, so the dashboard can't be encrypted. Not publishing.")
    cfg = json.loads((DATA / "config.json").read_text())
    f = lambda n: str(DATA / n)
    have = lambda n: (DATA / n).exists()
    SITE.mkdir(exist_ok=True)
    OUT_BLOBS.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, str(ROOT / "dashboard" / "build_dashboard.py"),
            "--location", f("LOCATION INFO.xlsx"), "--style", f("STYLE INFO.xlsx"),
            "--class-index", f("Class Group Index.xlsx"), "--store-index", f("Store Index.xlsx"),
            "--season", cfg["season"], "--week", cfg["week"], "--out", str(SITE / "index.html")]
    if have("MFP Upload.xlsx"):
        args += ["--mfp", f("MFP Upload.xlsx"), "--mfp-bridge-out", str(OUT_BLOBS / "mfp_bridge_out.xlsx")]
        if have("Index MFP.xlsx"):
            args += ["--mfp-index", f("Index MFP.xlsx")]
        if have("MFP Bridge Overrides.xlsx"):
            args += ["--mfp-bridge", f("MFP Bridge Overrides.xlsx")]
    if have("Aged Health.xlsx"):
        args += ["--aged", f("Aged Health.xlsx"), "--aged-bridge-out", str(OUT_BLOBS / "aged_bridge_out.xlsx")]
    if have("ASR OOS.xlsx"):
        args += ["--asr", f("ASR OOS.xlsx")]
    if have("Promo.xlsx"):
        args += ["--promo", f("Promo.xlsx")]
    subprocess.run(args, check=True, cwd=ROOT / "dashboard")
    # blob keys are the bare ids the refresh function serves
    for p in OUT_BLOBS.glob("*.xlsx"):
        shutil.move(p, p.with_suffix(""))
    (SITE / "build.json").write_text(json.dumps({"batch": cfg.get("batch", ""), "season": cfg["season"], "week": cfg["week"]}))
    print("netlify build: done", cfg["season"], cfg["week"])


if __name__ == "__main__":
    main()
