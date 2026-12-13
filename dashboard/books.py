"""Reading a weekly report that may come as several files.

A big export is sometimes split across files (each with the same layout). Every reader calls read_excel with the
report's path or a list of paths; the parts are read with the same options and joined in order:
- headings read by pandas (header=N): every part must have the same headings (SKU and Style Colour count as one);
- no headings (header=None): each later part's leading rows that repeat the first part's title / heading rows, or
  are blank, are dropped, and every part must have the same number of columns;
- rows of a later part that repeat a row already read (an overlap where the export was split) are dropped.
A sniff of the top rows (nrows) reads the first part only.
"""
import os
import re

import pandas as pd


def paths_of(path):
    """A path or a list of paths -> a list (a one-item list stays as it is)."""
    if isinstance(path, (list, tuple)):
        return [p for p in path if p]
    return [path]


def first(path):
    return paths_of(path)[0]


# headings that mean the same column: a style colour export and a SKU export (Cosmetics, Hardgoods, ...) of one
# report join, so "SKU" in one part matches "Style Colour" in another (and their descriptions)
_SAME = {**{k: "style colour" for k in ("sku", "sku id", "sku code", "style colour", "style color", "style colour id",
                                          "style color id", "style colour / sku")},
         **{k: "style colour description" for k in ("sku description", "sku desc", "style colour description",
                                                     "style colour desc", "style color description",
                                                     "style colour / sku description")}}


def _norm(v):
    s = "" if pd.isna(v) else re.sub(r"\s+", " ", str(v)).strip().lower()
    return _SAME.get(s, s)


def _key(row):
    return tuple(_norm(v) for v in row)


def read_excel(path, **kw):
    kw.setdefault("engine", "calamine")
    ps = paths_of(path)
    if len(ps) == 1 or "nrows" in kw:
        return pd.read_excel(ps[0], **kw)
    name = lambda p: os.path.basename(str(p))
    frames = [pd.read_excel(p, **kw) for p in ps]
    if kw.get("header", 0) is None:
        width = frames[0].shape[1]
        top = {_key(r) for r in frames[0].head(8).itertuples(index=False)}
        for i in range(1, len(frames)):
            f = frames[i]
            if f.shape[1] != width:
                raise SystemExit(f"{name(ps[i])} has {f.shape[1]} columns but {name(ps[0])} has {width}: the parts of one report "
                                 "must share one layout.")
            k = 0
            while k < min(len(f), 8):
                rk = _key(f.iloc[k])
                if rk in top or not any(rk):
                    k += 1
                else:
                    break
            frames[i] = f.iloc[k:]
    else:
        cols = list(frames[0].columns)
        for i in range(1, len(frames)):
            if [_norm(c) for c in frames[i].columns] != [_norm(c) for c in cols]:
                raise SystemExit(f"{name(ps[i])} has different headings from {name(ps[0])}: the parts of one report must share one layout.")
            frames[i].columns = cols
    # overlap: rows of a later part already read from an earlier one
    seen, keep, dropped = set(), [], 0
    for i, f in enumerate(frames):
        h = pd.util.hash_pandas_object(f.astype(str), index=False)
        if i:
            m = ~h.isin(seen).to_numpy()
            dropped += int((~m).sum())
            f = f[m]
        seen.update(h.tolist())
        keep.append(f)
    out = pd.concat(keep, ignore_index=True)
    print(f"{name(ps[0])}: joined {len(ps)} files, {len(out):,} rows{f', {dropped:,} repeated rows dropped' if dropped else ''}")
    return out
