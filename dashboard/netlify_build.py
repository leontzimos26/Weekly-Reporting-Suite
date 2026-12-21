"""Netlify build: rebuild the dashboard from the files the refresh-data plugin pulled into .refresh-data/.

Writes site/index.html (always password-encrypted), site/build.json (which upload batch is live, for the
Data refresh page's progress bar) and the class group bridge workbooks as deploy-scoped blobs.
"""
import datetime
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
INDEX_FILES = {"class_index": "Class Group Index.xlsx", "store_index": "Store Index.xlsx",
               "mfp_index": "Index MFP.xlsx"}
# weekly reports, which can come as several files: file id -> name (see FILES in refresh.mts)
WEEKLY_FILES = {"location": "LOCATION INFO.xlsx", "style": "STYLE INFO.xlsx", "mfp": "MFP Upload.xlsx", "aged": "Aged Health.xlsx",
                "asr": "ASR Sku list detail.xlsx", "oos_loc": "MYER OOS LOCATION.xlsx", "promo": "Promo.xlsx", "cs": "Customer Spend Report.xlsx"}
PART = 4 * 1024 * 1024  # function responses are capped, so a table is kept and downloaded in parts (as uploads are)


def fail(message):
    """Stop the build with message, kept in .refresh-data/failure.txt for the refresh-data plugin to report on the
    Data refresh page."""
    try:
        DATA.mkdir(exist_ok=True)
        (DATA / "failure.txt").write_text(message)
    except OSError:
        pass
    sys.exit(message)


def run_build(args):
    """Run the dashboard build, its output streaming to the log; on failure stop with the build's own last error
    line (a clear message such as "LOCATION INFO: ... blank Location ID", or the last line of a traceback)."""
    p = subprocess.Popen(args, cwd=ROOT / "dashboard", stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    tail = []
    for line in p.stdout:
        print(line, end="", flush=True)
        if line.strip():
            tail = (tail + [line.strip()])[-40:]
    if p.wait():
        last = tail[-1] if tail else ""
        msg = last.split(": ", 1)[1] if last.startswith(("SystemExit: ", "ValueError: ", "KeyError: ")) else last
        fail(f"The dashboard build stopped: {msg or 'see the Netlify deploy log'}")


def joined_tables(cfg, parts):
    """Each weekly report uploaded in several files, joined into the one table the dashboard is built from, for the Data
    refresh page to download: blobs tbl_<file id>_<part>. Returns file id -> {v, parts, size, rows, sheets}, v being the
    uploads it was made from, so the page only offers a table made from the latest ones; {v, error} for one it couldn't make. (A report uploaded as one file
    is already that table; the page downloads the upload itself.) A table that can't be written never stops the build."""
    out = {}
    for fid, name in WEEKLY_FILES.items():
        v = (cfg.get("uploads") or {}).get(fid) or []
        if len(v) < 2 or not (DATA / name).exists():
            continue
        tmp = DATA / f"joined-{fid}.xlsx"
        try:
            from books import write_joined
            info = write_joined(parts(name), tmp)
            n = 0
            with open(tmp, "rb") as f:
                while chunk := f.read(PART):
                    (OUT_BLOBS / f"tbl_{fid}_{n}").write_bytes(chunk)
                    n += 1
            out[fid] = {"v": v, "parts": n, "size": tmp.stat().st_size, **info}
        except (Exception, SystemExit) as e:
            why = str(e) if isinstance(e, SystemExit) else f"{type(e).__name__}: {e}"
            out[fid] = {"v": v, "error": why[:500]}
            print(f"WARNING: {name}: couldn't write the joined table for download ({why})")
        finally:
            tmp.unlink(missing_ok=True)
    return out


def keep_live():
    """Production build with no data uploaded yet: republish the last published (already encrypted)
    dashboard so code and settings changes still deploy. The copy comes from the Blobs store (see the
    refresh-data plugin); fetching the live page doesn't work while the site needs Netlify team login."""
    SITE.mkdir(exist_ok=True)
    stored = DATA / "live" / "index.html"
    if stored.exists() and b'const ENC = {"salt"' in stored.read_bytes():
        shutil.copy(stored, SITE / "index.html")
        shutil.copy(DATA / "live" / "build.json", SITE / "build.json")
        if (DATA / "live" / "styles.bin").exists():  # the style data the stored page loads on demand
            shutil.copy(DATA / "live" / "styles.bin", SITE / "styles.bin")
        print("netlify build: no uploaded data yet; republished the last published dashboard")
        return
    sys.exit("No data has been uploaded yet, and there's no stored copy of the live dashboard to republish. "
             "The live site is unchanged. Upload the files on the Data refresh page, then deploy again.")


def build_sample():
    """Deploy preview or branch deploy with no data uploaded: build from the synthetic test data
    (tests/make_fixtures.py) so the preview still shows the code changes. Never used in production."""
    sample = ROOT / ".sample-data"
    subprocess.run([sys.executable, str(ROOT / "tests" / "make_fixtures.py"), str(sample)], check=True)
    SITE.mkdir(exist_ok=True)
    s = lambda n: str(sample / n)
    subprocess.run([sys.executable, str(ROOT / "dashboard" / "build_dashboard.py"),
                    "--location", s("LOCATION INFO.xlsx"), "--style", s("STYLE INFO.xlsx"),
                    "--class-index", s("Class Group Index.xlsx"), "--store-index", s("Store Index.xlsx"),
                    "--season", "Summer", "--week", "Week 18", "--mfp", s("MFP Upload.xlsx"), "--mfp-index", s("Index MFP.xlsx"),
                    "--aged", s("Aged Health.xlsx"), "--asr", s("ASR Sku list detail.xlsx"), "--oos-loc", s("MYER OOS LOCATION.xlsx"), "--promo", s("Promo.xlsx"), "--cs", s("Customer Spend Report.xlsx"),
                    "--out", str(SITE / "index.html"), "--style-out", str(SITE / "styles.bin")], check=True, cwd=ROOT / "dashboard")
    (SITE / "build.json").write_text(json.dumps({"batch": "", "sample": True}))
    print("netlify build: no uploaded data; preview built from the synthetic test data")


def main():
    if not os.environ.get("DASHBOARD_PASSWORD"):
        sys.exit("DASHBOARD_PASSWORD is not set in the Netlify environment, so the dashboard can't be encrypted. Not publishing.")
    if not (DATA / "config.json").exists():
        return keep_live() if os.environ.get("CONTEXT", "production") == "production" else build_sample()
    cfg = json.loads((DATA / "config.json").read_text())
    f = lambda n: str(DATA / n)
    have = lambda n: (DATA / n).exists()

    def parts(n):
        """A report and its other files when it was uploaded in several ("<name> (2).xlsx", "(3)", ... in order)."""
        stem = n[:-5]
        more = sorted(DATA.glob(f"{stem} (*).xlsx"), key=lambda q: int(q.stem.rsplit("(", 1)[1].rstrip(")")) if q.stem.rsplit("(", 1)[1].rstrip(")").isdigit() else 0)
        return [f(n)] + [str(q) for q in more]
    SITE.mkdir(exist_ok=True)
    OUT_BLOBS.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, str(ROOT / "dashboard" / "build_dashboard.py"),
            "--location", *parts("LOCATION INFO.xlsx"), "--style", *parts("STYLE INFO.xlsx"),
            "--season", cfg["season"], "--week", cfg["week"], "--out", str(SITE / "index.html"),
            "--style-out", str(SITE / "styles.bin")]  # style data loads when a style tab opens
    # index files: optional (the refresh-data plugin fills in the live build's copy when there's no upload)
    if have("Class Group Index.xlsx"):
        args += ["--class-index", f("Class Group Index.xlsx")]
    if have("Store Index.xlsx"):
        args += ["--store-index", f("Store Index.xlsx")]
    if have("MFP Upload.xlsx"):
        args += ["--mfp", *parts("MFP Upload.xlsx"), "--mfp-bridge-out", str(OUT_BLOBS / "mfp_bridge_out.xlsx")]
        if have("Index MFP.xlsx"):
            args += ["--mfp-index", f("Index MFP.xlsx")]
    if have("Aged Health.xlsx"):
        args += ["--aged", *parts("Aged Health.xlsx"), "--aged-bridge-out", str(OUT_BLOBS / "aged_bridge_out.xlsx")]
    if have("ASR Sku list detail.xlsx"):
        args += ["--asr", *parts("ASR Sku list detail.xlsx")]
    if have("Promo.xlsx"):
        args += ["--promo", *parts("Promo.xlsx")]
    if have("MYER OOS LOCATION.xlsx"):
        args += ["--oos-loc", *parts("MYER OOS LOCATION.xlsx")]
    if have("Customer Spend Report.xlsx"):
        args += ["--cs", *parts("Customer Spend Report.xlsx")]
    run_build(args)
    # keep the index files this build used, so the Data refresh page can offer the live versions
    # even when they were never uploaded through it (keys: idx_<file id>, see FILES in refresh.mts)
    used = {}
    for fid, name in INDEX_FILES.items():
        if have(name):
            shutil.copy(f(name), OUT_BLOBS / f"idx_{fid}.xlsx")
            used[fid] = (DATA / name).stat().st_size
    (OUT_BLOBS / "idx_meta.json").write_text(json.dumps({"built": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z"), "files": used,
                                                         "tables": joined_tables(cfg, parts)}))
    # blob keys are the bare ids the refresh function serves
    for p in [*OUT_BLOBS.glob("*.xlsx"), *OUT_BLOBS.glob("*.json")]:
        shutil.move(p, p.with_suffix(""))
    (SITE / "build.json").write_text(json.dumps({"batch": cfg.get("batch", ""), "season": cfg["season"], "week": cfg["week"]}))
    print("netlify build: done", cfg["season"], cfg["week"])


if __name__ == "__main__":
    main()
