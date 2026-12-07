"""First Google Images result for Top 10 style cards, via SerpApi (build time).

Looks up the styles most likely to appear on the Top 10 page and embeds a small
thumbnail of each as a data URI, so viewers' browsers never call Google or SerpApi.
Results are cached in a JSON file so a style is only looked up once.
Needs SERPAPI_KEY in the environment and network access to serpapi.com.
"""
import base64
import json
import os
import pathlib
import urllib.parse
import urllib.request

API = "https://serpapi.com/search.json"


def _get(url, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "weekly-dashboard-build"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(), r.headers.get("Content-Type", "")


def _lookup(query, key):
    """Return (thumbnail_data_uri_or_url, source_page) for the first image result, or None."""
    qs = urllib.parse.urlencode({"engine": "google_images", "q": query, "gl": "au", "hl": "en", "api_key": key})
    data = json.loads(_get(f"{API}?{qs}")[0])
    for res in data.get("images_results", [])[:3]:
        for field in ("serpapi_thumbnail", "thumbnail"):
            src = res.get(field)
            if not src:
                continue
            try:
                raw, ctype = _get(src, timeout=20)
                if ctype.startswith("image/") and len(raw) < 60_000:
                    return "data:" + ctype.split(";")[0] + ";base64," + base64.b64encode(raw).decode("ascii"), res.get("link", "")
            except Exception:
                pass  # host not reachable from the build; try the next option
        if res.get("thumbnail", "").startswith("https://"):
            return res["thumbnail"], res.get("link", "")  # hot-link as a last resort
    return None


def candidate_styles(sty, tpc_of, per_group=10):
    """Styles that can show on the Top 10 page: top 10 nationally by each rank and period,
    plus the top 10 by sales $ in each TPC. Ordered by priority."""
    out = []
    def add(frame, col):
        codes = frame.nlargest(per_group, col)["_code" if "_code" in frame else "Style"]
        for s in codes:
            s = int(s) if str(s).isdigit() else s  # style colour codes may be text
            if s not in out:
                out.append(s)
    for col in ["Sales $", "Sales $ HTD", "Sales Un", "Sales Un HTD", "2nd GP $", "2nd GP $ HTD"]:
        add(sty, col)
    tpc = sty["cg"].map(tpc_of)
    for _, grp in sty.groupby(tpc):
        add(grp, "Sales $")
    return out


def find_images(sty, tpc_of, query_of, cache_path, limit=30):
    """Return {style: {"src":..., "link":...}} for candidate styles. Silent no-op without a key."""
    key = os.environ.get("SERPAPI_KEY", "")
    cache_file = pathlib.Path(cache_path) if cache_path else None
    cache = json.loads(cache_file.read_text()) if cache_file and cache_file.exists() else {}
    want = candidate_styles(sty, tpc_of)
    looked = 0
    for s in want:
        if str(s) in cache or not key or looked >= limit:
            continue
        looked += 1
        try:
            hit = _lookup(query_of(s), key)
            cache[str(s)] = {"src": hit[0], "link": hit[1]} if hit else {}
        except Exception as e:  # network/quota problems never break the build
            print(f"image lookup stopped: {e}")
            break
    if cache_file and looked:
        cache_file.write_text(json.dumps(cache))
    found = {s: cache[str(s)] for s in want if cache.get(str(s), {}).get("src")}
    print(f"images: {len(found)} of {len(want)} candidate styles ({looked} new look-ups{'' if key else '; no SERPAPI_KEY'})")
    return found
