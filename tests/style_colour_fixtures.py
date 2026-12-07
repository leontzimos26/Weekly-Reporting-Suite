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


if __name__ == "__main__":
    fx, out = sys.argv[1], sys.argv[2]
    convert(f"{fx}/STYLE INFO.xlsx", f"{out}/STYLE INFO.xlsx", 3, 7)
    convert(f"{fx}/ASR OOS.xlsx", f"{out}/ASR OOS.xlsx", 1, 1, drop_location=True)
