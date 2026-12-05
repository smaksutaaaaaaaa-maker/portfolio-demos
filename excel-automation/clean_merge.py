"""Merge messy CSV/Excel exports into one clean, de-duplicated Excel report.

Usage:
    python clean_merge.py input_folder report.xlsx
"""
import re
import sys
from pathlib import Path

import pandas as pd
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

DATE_FORMATS = ["%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y", "%m-%d-%Y"]


def read_any(path: Path) -> pd.DataFrame:
    if path.suffix.lower() in (".xlsx", ".xls"):
        df = pd.read_excel(path, dtype=str)
    else:
        first = path.read_text(encoding="utf-8-sig").splitlines()[0]
        sep = ";" if first.count(";") > first.count(",") else ","
        df = pd.read_csv(path, sep=sep, encoding="utf-8-sig", dtype=str)
    df["Source file"] = path.name
    return df


def parse_date(value):
    if pd.isna(value):
        return pd.NaT
    s = str(value).strip()
    for fmt in DATE_FORMATS:
        try:
            return pd.to_datetime(s, format=fmt)
        except ValueError:
            continue
    return pd.NaT


def normalize_phone(value):
    digits = re.sub(r"\D", "", str(value or ""))
    if len(digits) == 10 and digits.startswith("0"):
        digits = "38" + digits
    if len(digits) == 12 and digits.startswith("380"):
        return "+" + digits
    return None


def clean(df: pd.DataFrame):
    issues = []
    out = df.copy()
    out["Client"] = out["Client"].astype(str).str.strip().str.title()
    out["Service"] = out["Service"].astype(str).str.strip().str.capitalize()
    out["Date"] = out["Date"].map(parse_date)
    out["Phone"] = out["Phone"].map(normalize_phone)
    out["Amount, UAH"] = pd.to_numeric(out["Amount, UAH"], errors="coerce")

    bad = out["Date"].isna() | out["Phone"].isna() | out["Amount, UAH"].isna()
    for _, r in out[bad].iterrows():
        problems = [n for n, ok in (("bad date", pd.isna(r["Date"])),
                                     ("bad phone", pd.isna(r["Phone"])),
                                     ("missing amount", pd.isna(r["Amount, UAH"]))) if ok]
        issues.append({"Order ID": r["Order ID"], "Source file": r["Source file"],
                       "Problem": ", ".join(problems)})
    out = out[~bad]

    key = ["Order ID"]
    dup_mask = out.duplicated(subset=key, keep="first")
    duplicates = out[dup_mask].copy()
    out = out[~dup_mask].sort_values("Date").reset_index(drop=True)
    return out, duplicates, pd.DataFrame(issues)


def summary(clean_df: pd.DataFrame) -> pd.DataFrame:
    s = clean_df.copy()
    s["Month"] = s["Date"].dt.strftime("%Y-%m")
    return (s.pivot_table(index="Service", columns="Month", values="Amount, UAH",
                          aggfunc="sum", fill_value=0, margins=True, margins_name="Total")
             .reset_index())


def style(ws):
    head = PatternFill("solid", fgColor="1F2937")
    for cell in ws[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = head
        cell.alignment = Alignment(horizontal="center")
    for i, col in enumerate(ws.columns, 1):
        width = max(len(str(c.value or "")) for c in col) + 2
        ws.column_dimensions[get_column_letter(i)].width = min(width, 40)
    ws.freeze_panes = "A2"
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            if hasattr(cell.value, "year"):
                cell.number_format = "yyyy-mm-dd"


def run(folder: Path, report: Path):
    files = sorted(p for p in folder.iterdir() if p.suffix.lower() in (".csv", ".xlsx", ".xls"))
    raw = pd.concat([read_any(p) for p in files], ignore_index=True)
    clean_df, dups, issues = clean(raw)
    with pd.ExcelWriter(report, engine="openpyxl") as xw:
        out = clean_df.copy()
        out["Date"] = out["Date"].dt.date
        out.to_excel(xw, "Clean data", index=False)
        summary(clean_df).to_excel(xw, "Summary", index=False)
        dups.assign(Date=dups["Date"].dt.date).to_excel(xw, "Duplicates removed", index=False)
        (issues if len(issues) else pd.DataFrame({"Problem": ["none"]})).to_excel(
            xw, "Needs review", index=False)
        for ws in xw.book.worksheets:
            style(ws)
    stats = {"files": len(files), "rows in": len(raw), "clean rows": len(clean_df),
             "duplicates removed": len(dups), "rows to review": len(issues)}
    return stats


if __name__ == "__main__":
    folder = Path(sys.argv[1] if len(sys.argv) > 1 else "input")
    report = Path(sys.argv[2] if len(sys.argv) > 2 else "report.xlsx")
    print(run(folder, report))
