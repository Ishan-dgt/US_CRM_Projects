"""Excel, CSV and PDF generation."""
import csv
import io
import re
from xml.sax.saxutils import escape

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter, landscape
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import KeepTogether, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

NAVY = "14355C"


def safe_csv(value):
    """Neutralise spreadsheet formula injection without mangling phone numbers."""
    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@", "\t", "\r") \
            and not re.fullmatch(r"[+\-]?[\d\-. ]+", value):
        return "'" + value
    return value


def to_csv(rows, columns):
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(columns)
    w.writerows([safe_csv(r[c]) for c in columns] for r in rows)
    return out.getvalue().encode("utf-8-sig")


def _cell(ws, row, col, value, bold=False, header=False):
    if value is not None and not isinstance(value, str) and pd.isna(value):
        value = None
    if hasattr(value, "item"):
        value = value.item()
    c = ws.cell(row=row, column=col, value=value)
    if isinstance(value, str):
        c.data_type = "s"  # never interpret text as a formula
    if bold:
        c.font = Font(bold=True)
    if header:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor=NAVY)
        c.alignment = Alignment(wrap_text=True, vertical="center")


def to_xlsx(reports):
    wb = Workbook()
    wb.remove(wb.active)
    for rep in reports:
        ws = wb.create_sheet(rep["key"].title()[:31])
        ws.cell(1, 1, rep["title"]).font = Font(bold=True, size=14, color=NAVY)
        ws.cell(2, 1, f"Generated {rep['generated']} US Central - synthetic data")
        row = 4
        for label, value in rep["summary"]:
            _cell(ws, row, 1, label, bold=True)
            _cell(ws, row, 2, value)
            row += 1
        for name, df in rep["tables"]:
            row += 1
            _cell(ws, row, 1, name, bold=True)
            row += 1
            for i, col in enumerate(df.columns, 1):
                _cell(ws, row, i, str(col), header=True)
            for values in df.itertuples(index=False):
                row += 1
                for i, v in enumerate(values, 1):
                    _cell(ws, row, i, v)
            row += 1
        for head, lines in (("Insights", rep["insights"]), ("Recommendations", rep["recommendations"])):
            row += 1
            _cell(ws, row, 1, head, bold=True)
            for line in lines:
                row += 1
                _cell(ws, row, 1, line)
        ws.column_dimensions["A"].width = 34
        for i in range(2, 11):
            ws.column_dimensions[get_column_letter(i)].width = 19
        ws.page_setup.orientation = "landscape"
        ws.sheet_properties.pageSetUpPr.fitToPage = True
        ws.page_setup.fitToHeight = 0
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()


def to_pdf(reports, max_rows=30):
    out = io.BytesIO()
    doc = SimpleDocTemplate(out, pagesize=landscape(letter), leftMargin=36, rightMargin=36,
                            topMargin=36, bottomMargin=36, title="Customer Service Report")
    ss = getSampleStyleSheet()
    small = ss["BodyText"].clone("small", fontSize=8, leading=10)
    head = small.clone("head", textColor=colors.white, fontName="Helvetica-Bold")
    story = []

    def fmt(v):
        if v is None or (not isinstance(v, str) and pd.isna(v)):
            return "-"
        if isinstance(v, float) and v.is_integer():
            v = int(v)
        return escape(str(v))

    for n, rep in enumerate(reports):
        if n:
            story.append(PageBreak())
        story += [Paragraph(escape(rep["title"]), ss["Title"]),
                  Paragraph(f"Generated {rep['generated']} US Central. Synthetic data only. Confidential.", small),
                  Spacer(1, 10)]
        story += [Paragraph(f"<b>{escape(k)}:</b> {fmt(v)}", ss["BodyText"]) for k, v in rep["summary"]]
        for name, df in rep["tables"]:
            story += [Spacer(1, 8), Paragraph(escape(name), ss["Heading3"])]
            if df.empty:
                story.append(Paragraph("No records.", small))
                continue
            data = [[Paragraph(escape(str(c)), head) for c in df.columns]]
            data += [[Paragraph(fmt(v), small) for v in row]
                     for row in df.head(max_rows).astype(object).itertuples(index=False)]
            table = Table(data, repeatRows=1, colWidths=[doc.width / len(df.columns)] * len(df.columns))
            table.setStyle(TableStyle([
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#" + NAVY)),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#c9d2de")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f2f5f9")])]))
            story.append(table)
            if len(df) > max_rows:
                story.append(Paragraph(f"Showing {max_rows} of {len(df)} rows; the Excel export has all.", small))
        for title, lines in (("Insights", rep["insights"]), ("Recommendations", rep["recommendations"])):
            story.append(KeepTogether([Spacer(1, 8), Paragraph(title, ss["Heading3"])] +
                                      [Paragraph("• " + escape(x), ss["BodyText"]) for x in lines]))
    doc.build(story)
    return out.getvalue()
