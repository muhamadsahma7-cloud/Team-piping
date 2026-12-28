"""The Daily, Weekly and Monthly report as an Excel file. The first sheet is the
report itself, laid out to print on one A4 page; the lists are on the sheets after it."""

from __future__ import annotations

import io
from datetime import datetime

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side

import reports

_BLUE, _GREY, _RED, _GREEN = "1F4E79", "808080", "C00000", "2E7D32"
_THIN = Side(border_style="thin", color="BFBFBF")
_BOX = Border(top=_THIN, bottom=_THIN, left=_THIN, right=_THIN)
_COLS = 7                                    # the page is seven columns, A to G


def _table(ws, r: int, title: str, headers: list[str], rows: list[list],
           fmt: dict[int, str], *, wide_last: bool = False) -> int:
    """A titled table from row `r`; returns the row after it, with one blank.
    With `wide_last` the last column runs on to the edge of the page."""
    last = len(headers)
    ws.cell(r, 1, title).font = Font(bold=True, size=11, color=_BLUE)
    r += 1
    for n, vals in enumerate([headers, *rows]):
        for j, v in enumerate(vals, 1):
            c = ws.cell(r, j, v)
            c.border = _BOX
            text = wide_last and j == last
            c.alignment = Alignment(horizontal="left" if j == 1 or text else "center",
                                    vertical="center", wrap_text=True)
            if n == 0:
                c.font = Font(bold=True, color="FFFFFF")
                c.fill = PatternFill("solid", start_color=_BLUE)
            else:
                c.font = Font(bold=j == 1)
                if j in fmt:
                    c.number_format = fmt[j]
        if wide_last:
            for j in range(last + 1, _COLS + 1):
                ws.cell(r, j).border = _BOX
            ws.merge_cells(start_row=r, start_column=last, end_row=r, end_column=_COLS)
            if n:                            # a merged cell doesn't grow by itself
                ws.row_dimensions[r].height = 15 * max(1, -(-len(str(vals[-1])) // 55))
        r += 1
    return r + 1


def build(title: str, label: str, project: str, *, note: str, heads: tuple[str, str],
          acts: list[dict], other: list[tuple], todate: list[tuple],
          concerns: pd.DataFrame | None, sheets: dict[str, pd.DataFrame]) -> bytes:
    """heads: column headings of the period and the one before it. acts: a dict each
    for fit-up and welding; crew is None for a client's copy. other: (what, now,
    before, number format). todate: (activity, done, total). concerns: None leaves
    the section out. sheets: sheet name -> list."""
    gen = f"Generated {datetime.now(reports.MYT):%Y-%m-%d %H:%M} MYT"
    wb = Workbook()
    ws = wb.active
    ws.title = title.capitalize()
    for col, w in zip("ABCDEFG", (26, 12, 13, 13, 13, 13, 14)):
        ws.column_dimensions[col].width = w
    ws.sheet_view.showGridLines = False

    ws.cell(1, 1, title).font = Font(bold=True, size=16, color=_BLUE)
    ws.cell(2, 1, " · ".join(x for x in (project, label) if x)).font = Font(bold=True, size=12)
    ws.cell(3, 1, " · ".join(x for x in (note, gen) if x)).font = Font(italic=True, size=9, color=_GREY)

    di, whole = "#,##0.00", "#,##0"
    planned, crew = any(x["plan"] > 0.005 for x in acts), acts[0]["crew"] is not None
    head = (["Output", "Joints", "Dia-inch"] + (["Plan", "Above / below"] if planned else [])
            + (["Crew", "Per person"] if crew else []))
    rows = [[x["name"], x["joints"], round(x["di"], 2)]
            + ([round(x["plan"], 2), round(x["di"] - x["plan"], 2)] if planned else [])
            + ([x["crew"], round(x["per"], 2) if x["per"] is not None else "—"] if crew else [])
            for x in acts]
    fmt = {2: whole, 3: di, len(head): di}
    if planned:
        fmt |= {4: di, 5: "+#,##0.00;-#,##0.00;0.00"}
    top = 5
    r = _table(ws, top, "FIT-UP AND WELDING", head, rows, fmt)
    if planned:
        for i in range(len(acts)):
            c = ws.cell(top + 2 + i, 5)
            c.font = Font(bold=True, color=_RED if c.value < 0 else _GREEN)

    start = r + 2
    r = _table(ws, r, "OTHER OUTPUT", ["Item", *heads],
               [[a, b, c] for a, b, c, _ in other], {})
    for i, x in enumerate(other):
        ws.cell(start + i, 2).number_format = ws.cell(start + i, 3).number_format = x[3]

    r = _table(ws, r, "PROJECT TO DATE (SHOP DIA-INCH)",
               ["Activity", "Done", "Total", "Done %", "Balance"],
               [[a, round(d, 2), round(t, 2), (d / t if t else 0), round(t - d, 2)]
                for a, d, t in todate],
               {2: di, 3: di, 4: "0.0%", 5: di})

    wo = sheets.get("By work order")
    if wo is not None and not wo.empty:
        r = _table(ws, r, "BY WORK ORDER (DIA-INCH)", ["WO no", "Fit-up", "Welding"],
                   [[w, float(a), float(b)]
                    for w, a, b in wo.itertuples(index=False)], {2: di, 3: di})

    if concerns is None:                     # a client's copy
        pass
    elif concerns.empty:
        ws.cell(r, 1, "AREAS OF CONCERN").font = Font(bold=True, size=11, color=_BLUE)
        ws.cell(r + 1, 1, "None logged.")
        r += 2
    else:
        many = concerns["Date"].nunique() > 1
        rows = [[f"{x['Category']}, {x['Date'][8:]}/{x['Date'][5:7]}" if many else x["Category"],
                 x["Raised by"], x["Concern"]] for x in concerns.astype(str).to_dict("records")]
        r = _table(ws, r, "AREAS OF CONCERN", ["Category", "Raised by", "Concern"], rows, {},
                   wide_last=True)

    ws.print_area = f"A1:G{r}"
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.page_setup.orientation = "portrait"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = ws.page_setup.fitToHeight = 1
    ws.print_options.horizontalCentered = True
    ws.page_margins.left = ws.page_margins.right = 0.5

    n = 1
    for sheet, d in (*sheets.items(), ("Areas of concern", concerns)):
        if d is not None and not d.empty:
            reports._write_report_sheet(wb, sheet, f"{sheet.upper()}  —  {label}", gen, d, index=n)
            n += 1
    for ws in wb.worksheets[1:]:             # the lists: page width, as long as they need
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.paperSize, ws.page_setup.fitToHeight = ws.PAPERSIZE_A4, 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
