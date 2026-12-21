"""Reading a weekly report that may come as several files.

A big export is sometimes split across files (each with the same layout). Every reader calls read_excel with the
report's path or a list of paths; the parts are read with the same options and joined in order:
- headings read by pandas (header=N): every part must have the same headings (SKU and Style Colour count as one);
- no headings (header=None): each later part's leading rows that repeat the first part's title / heading rows, or
  are blank, are dropped, and every part must have the same number of columns;
- rows of a later part that repeat a row already read (an overlap where the export was split) are dropped.
A sniff of the top rows (nrows) reads the first part only.
"""
import datetime as dt
import os
import re
import zipfile
from xml.sax.saxutils import escape, quoteattr

import pandas as pd
import python_calamine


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


# ---------- the joined table, as a workbook to download from the Data refresh page ----------
XL_ROWS = 1_048_576  # Excel's row limit for one sheet
_CTRL = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")
_XML = "<?xml version=\"1.0\" encoding=\"UTF-8\" standalone=\"yes\"?>\n"
_NS = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_PKG = "http://schemas.openxmlformats.org/package/2006"
_EPOCH = dt.datetime(1899, 12, 30)


def _col(i):
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _cells(col, values, r0, strings):
    """One column of a block of rows as cell XML ("" for a blank); text goes to the shared strings."""
    out = []
    for r, v in enumerate(values, r0):
        if v is None or v is pd.NaT or v == "" or v != v:
            out.append("")
        elif isinstance(v, str):
            out.append(f'<c r="{col}{r}" t="s"><v>{strings.setdefault(v, len(strings))}</v></c>')
        elif isinstance(v, bool):
            out.append(f'<c r="{col}{r}" t="b"><v>{int(v)}</v></c>')
        elif isinstance(v, (int, float)):
            out.append(f'<c r="{col}{r}"><v>{v!r}</v></c>')
        elif isinstance(v, dt.datetime):
            d = v.replace(tzinfo=None) - _EPOCH
            out.append(f'<c r="{col}{r}" s="{2 if d.seconds else 1}"><v>{d.days + d.seconds / 86400!r}</v></c>')
        elif isinstance(v, dt.date):
            out.append(f'<c r="{col}{r}" s="1"><v>{(v - _EPOCH.date()).days}</v></c>')
        else:
            out.append(f'<c r="{col}{r}" t="s"><v>{strings.setdefault(str(v), len(strings))}</v></c>')
    return out


def write_xlsx(df, path, sheet="Sheet1", limit=XL_ROWS):
    """A frame read with header=None -> a workbook with the same rows and cells (no heading row is added). Written
    straight to XML: these tables run to hundreds of thousands of rows. Past Excel's row limit the rows carry on in
    further sheets. Returns the number of sheets."""
    names = [sheet] + [f"{sheet[:25]} ({k})" for k in range(2, (max(len(df), 1) - 1) // limit + 2)]
    strings, cols, step = {}, [_col(i) for i in range(df.shape[1])], 20_000
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
        for k in range(len(names)):
            part = df.iloc[k * limit:(k + 1) * limit]
            with z.open(f"xl/worksheets/sheet{k + 1}.xml", "w") as f:
                f.write(f'{_XML}<worksheet xmlns="{_NS}"><sheetData>'.encode())
                for a in range(0, len(part), step):
                    block = part.iloc[a:a + step]
                    by_col = [_cells(c, block.iloc[:, i].tolist(), a + 1, strings) for i, c in enumerate(cols)]
                    f.write("".join(f'<row r="{r}">{"".join(cs)}</row>' for r, cs in enumerate(zip(*by_col), a + 1)).encode())
                f.write(b"</sheetData></worksheet>")
        with z.open("xl/sharedStrings.xml", "w") as f:
            f.write(f'{_XML}<sst xmlns="{_NS}" uniqueCount="{len(strings)}">'.encode())
            f.write("".join(f'<si><t xml:space="preserve">{escape(_CTRL.sub("", s))}</t></si>' for s in strings).encode())
            f.write(b"</sst>")
        ids = range(1, len(names) + 1)
        z.writestr("xl/styles.xml", f'{_XML}<styleSheet xmlns="{_NS}"><fonts count="1"><font><sz val="11"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="3"><xf/><xf numFmtId="14" applyNumberFormat="1"/><xf numFmtId="22" applyNumberFormat="1"/></cellXfs>'
                   '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')
        z.writestr("xl/workbook.xml", f'{_XML}<workbook xmlns="{_NS}" xmlns:r="{_REL}"><sheets>'
                   + "".join(f'<sheet name={quoteattr(n)} sheetId="{i}" r:id="rId{i}"/>' for i, n in zip(ids, names)) + "</sheets></workbook>")
        rel = lambda i, kind, target: f'<Relationship Id="rId{i}" Type="{_REL}/{kind}" Target="{target}"/>'
        z.writestr("xl/_rels/workbook.xml.rels", f'{_XML}<Relationships xmlns="{_PKG}/relationships">'
                   + "".join(rel(i, "worksheet", f"worksheets/sheet{i}.xml") for i in ids)
                   + rel(len(names) + 1, "sharedStrings", "sharedStrings.xml") + rel(len(names) + 2, "styles", "styles.xml") + "</Relationships>")
        z.writestr("_rels/.rels", f'{_XML}<Relationships xmlns="{_PKG}/relationships">{rel(1, "officeDocument", "xl/workbook.xml")}</Relationships>')
        ct = "application/vnd.openxmlformats-officedocument.spreadsheetml"
        z.writestr("[Content_Types].xml", f'{_XML}<Types xmlns="{_PKG}/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   f'<Override PartName="/xl/workbook.xml" ContentType="{ct}.sheet.main+xml"/>'
                   + "".join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="{ct}.worksheet+xml"/>' for i in ids)
                   + f'<Override PartName="/xl/sharedStrings.xml" ContentType="{ct}.sharedStrings+xml"/>'
                   f'<Override PartName="/xl/styles.xml" ContentType="{ct}.styles+xml"/></Types>')
    return len(names)


def write_joined(paths, out):
    """The parts of one report -> one workbook holding the table the build makes of them (title and heading rows once,
    repeated rows dropped), in the report's own layout, so it can be uploaded again as a single file."""
    df = read_excel(paths, header=None, keep_default_na=False)  # text such as "NA" stays text
    with python_calamine.CalamineWorkbook.from_path(str(first(paths))) as wb:
        sheet = wb.sheet_names[0]
    return {"rows": len(df), "sheets": write_xlsx(df, out, sheet)}
