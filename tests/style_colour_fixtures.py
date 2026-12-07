"""Copies of the synthetic STYLE INFO and ASR OOS exports at style colour level: the Style heading becomes
"Style Colour" and each code gets a colour suffix (text codes, as a style colour export may have)."""
import sys
import openpyxl


def convert(src, dst, head_row, col, drop_location=False):
    wb = openpyxl.load_workbook(src)
    ws = wb.active
    if drop_location:  # the style colour ASR export has no location columns
        ws.delete_cols(3, 2)
    ws.cell(head_row, col).value = "Style Colour"
    for r in range(head_row + 1, ws.max_row + 1):
        c = ws.cell(r, col)
        if c.value not in (None, ""):
            c.value = f"{int(c.value)}-01"
    wb.save(dst)


def national_oos(src, dst):
    """The OOS Data export: the location file summed over locations (no Location columns), with group headings
    on a first row over the measure names, as the cube exports it."""
    import pandas as pd
    df = pd.read_excel(src)
    dims = ["Class Group ID", "Class Group DESC", "Supplier ID", "Supplier DESC", "Brand ID", "Quintile SHORT_DESC"]
    meas = [c for c in df.columns if c not in dims + ["Location ID", "Location DESC"]]
    g = df.groupby(dims, dropna=False)[meas].sum().reset_index()
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = "Cube OOS Quintile Trend Summary"
    ws.append(dims + ["SKU Counts LW"] + [None] * (len(meas) - 1))
    ws.append([None] * len(dims) + meas)
    for r in g.itertuples(index=False):
        ws.append([None if (isinstance(v, float) and v != v) else v for v in r])
    wb.save(dst)


if __name__ == "__main__":
    fx, out = sys.argv[1], sys.argv[2]
    convert(f"{fx}/STYLE INFO.xlsx", f"{out}/STYLE INFO.xlsx", 3, 7)
    convert(f"{fx}/ASR OOS.xlsx", f"{out}/ASR OOS.xlsx", 1, 1, drop_location=True)
    national_oos(f"{fx}/MYER OOS LOCATION.xlsx", f"{out}/MYER OOS Data.xlsx")
