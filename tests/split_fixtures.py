"""A report uploaded in several files: each fixture split in two at its middle row, both parts keeping the rows above
the data (title and heading rows), and the second part repeating the last data row of the first (an overlap the
build must drop). A dashboard built from the parts must match one built from the whole files.

Usage: python split_fixtures.py <out dir> <heading row> <file> [<heading row> <file> ...]
Writes "<name> (1).xlsx" and "<name> (2).xlsx" into the out dir.
"""
import pathlib
import sys

import openpyxl


def split(src, head_row, out):
    rows = list(openpyxl.load_workbook(src, read_only=True).active.iter_rows(values_only=True))
    top, data = rows[:head_row], rows[head_row:]
    mid = len(data) // 2
    stem = pathlib.Path(src).stem
    for k, part in enumerate([data[:mid], data[mid - 1:]], 1):
        wb = openpyxl.Workbook(write_only=True)
        ws = wb.create_sheet("Sheet1")
        for r in top + part:
            ws.append(list(r))
        wb.save(pathlib.Path(out) / f"{stem} ({k}).xlsx")


if __name__ == "__main__":
    out, rest = sys.argv[1], sys.argv[2:]
    for i in range(0, len(rest), 2):
        split(rest[i + 1], int(rest[i]), out)
