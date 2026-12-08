"""Xuất báo cáo rà soát ra Word (.docx) và Excel (.xlsx)."""

from io import BytesIO

import docx
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

from app.review.models import Finding, ReviewRun

SEV_VI = {"error": "Lỗi", "warning": "Cảnh báo", "info": "Ghi chú"}
CAT_VI = {"validity": "Hiệu lực văn bản", "rule": "Thông số kỹ thuật", "judge": "Điều khoản định tính", "coverage": "Phạm vi rà soát"}
FILL = {"error": "F8CBAD", "warning": "FFE699", "info": "DDEBF7"}


def to_docx(run: ReviewRun, findings: list[Finding], title: str = "") -> bytes:
    d = docx.Document()
    d.add_heading(f"Phiếu rà soát tuân thủ — {title}".strip(" —"), level=1)
    d.add_paragraph(f"Ngày áp dụng hiệu lực: {run.at_date.isoformat()} · Lỗi: {sum(f.severity == 'error' for f in findings)}"
                    f" · Cảnh báo: {sum(f.severity == 'warning' for f in findings)}")
    d.add_paragraph("Công cụ hỗ trợ rà soát; mọi kết luận do người có chuyên môn xác nhận.").italic = True
    table = d.add_table(rows=1, cols=5)
    table.style = "Table Grid"
    for cell, text in zip(table.rows[0].cells, ("STT", "Mức độ", "Nhóm", "Nội dung", "Căn cứ / vị trí"), strict=True):
        cell.text = text
    for i, f in enumerate(findings, start=1):
        row = table.add_row().cells
        row[0].text, row[1].text, row[2].text = str(i), SEV_VI[f.severity], CAT_VI.get(f.category, f.category)
        row[3].text = f.message + (f"\nTrong hồ sơ: {f.evidence}" if f.evidence else "")
        row[4].text = "\n".join(x for x in (f.clause, f.location) if x)
    buffer = BytesIO()
    d.save(buffer)
    return buffer.getvalue()


def to_xlsx(run: ReviewRun, findings: list[Finding]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Kết quả rà soát"
    ws.append(["STT", "Mức độ", "Nhóm", "Nội dung", "Trong hồ sơ", "Căn cứ", "Vị trí"])
    for cell in ws[1]:
        cell.font = Font(bold=True)
    for i, f in enumerate(findings, start=1):
        ws.append([i, SEV_VI[f.severity], CAT_VI.get(f.category, f.category), f.message, f.evidence or "",
                   f.clause or "", f.location or ""])
        for column in range(2, 8):
            ws.cell(row=i + 1, column=column).data_type = "s"
        ws.cell(row=i + 1, column=2).fill = PatternFill("solid", fgColor=FILL[f.severity])
    for col, width in zip("ABCDEFG", (6, 11, 20, 60, 40, 50, 24), strict=True):
        ws.column_dimensions[col].width = width
    buffer = BytesIO()
    wb.save(buffer)
    return buffer.getvalue()
