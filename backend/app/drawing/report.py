from collections.abc import Sequence
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from app.drawing.dossier import MARK_TEXT, NEED_TEXT, Dossier
from app.drawing.legal import LegalCheck
from app.drawing.models import Conclusion, RoadModel, RuleMode, RuleOutcome, Violation


def format_station(station: float) -> str:
    km, metres = divmod(round(abs(station)), 1000)
    return f"Km {'-' if station < 0 else ''}{km}+{metres:03d}"


_STATUS = {
    "pass": "Không thấy vi phạm",
    "fail": "Có phát hiện",
    "not_applicable": "Không áp dụng",
    "insufficient_data": "Thiếu dữ liệu",
    "error": "Lỗi xử lý",
}
VALIDITY = {
    "in_force": "Còn hiệu lực",
    "partially_amended": "Còn hiệu lực, đã sửa đổi",
    "expired": "Hết hiệu lực",
    "not_yet_effective": "Chưa có hiệu lực",
    "unknown": "Chưa rõ",
    "not_found": "Chưa có trong cơ sở dữ liệu",
}
_CONCLUSION = {
    "no_basis": "Không đủ căn cứ: chưa có luật nào được đánh giá.",
    "partial": "Một phần: còn luật thiếu dữ liệu hoặc lỗi, chưa thể kết luận cả tuyến.",
    "complete": "Mọi luật áp dụng đã được đánh giá.",
}


def build_report_xlsx(
    violations: Sequence[Violation],
    model: RoadModel | None = None,
    *,
    outcomes: Sequence[RuleOutcome] | None = None,
    mode: RuleMode | None = None,
    conclusion: Conclusion | None = None,
    legal: LegalCheck | None = None,
    dossier: Dossier | None = None,
) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Sai phạm"
    if any(v.confidence == "needs_review" for v in violations):
        sheet.append(["Cảnh báo ngưỡng chưa xác minh. Cần đối chiếu với văn bản gốc."])
        sheet.merge_cells("A1:M1")
        sheet["A1"].font = Font(bold=True, color="A13B00")
    sheet.append(
        [
            "Mã",
            "Luật",
            "Mức",
            "Lý trình từ",
            "Đến",
            "Đo được",
            "Yêu cầu",
            "Đơn vị",
            "Văn bản",
            "Điều/mục",
            "Bảng",
            "Độ tin cậy",
            "Diễn giải",
        ]
    )
    header = sheet.max_row
    for cell in sheet[header]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="18516B")
    sheet.freeze_panes = f"D{header + 1}"
    for i, width in enumerate((12, 16, 14, 17, 17, 14, 14, 10, 26, 20, 42, 20, 62), 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    for v in violations:
        sheet.append(
            [
                v.id,
                v.rule_id,
                v.severity,
                format_station(v.sta_from),
                format_station(v.sta_to),
                v.measured.value,
                f"{v.required.op} {v.required.value:g}",
                v.required.unit,
                v.citation.doc,
                v.citation.clause,
                v.citation.table,
                v.confidence,
                v.explanation,
            ]
        )
        for cell in sheet[sheet.max_row]:
            cell.alignment = Alignment(wrap_text=True, vertical="top")
            if cell.data_type == "f":
                cell.data_type = "s"
    sheet.auto_filter.ref = f"A{header}:M{sheet.max_row}"
    if model:
        scope = workbook.create_sheet("Phạm vi")
        scope.column_dimensions["A"].width = 24
        scope.column_dimensions["B"].width = 100
        scope.append(["Dự án", model.project.name])
        scope.append(["Tệp", model.source.file])
        scope.append(["Hệ tọa độ", model.project.crs])
        scope.append(["Tốc độ (km/h)", model.project.design_speed_kmh])
        scope.append(["Giới hạn", "Rà soát sơ bộ. Không dùng để kết luận tuân thủ hay làm hồ sơ thi công."])
        if mode:
            scope.append(["Chế độ luật", "Đã duyệt (chỉ luật đã xác minh)" if mode == "verified" else "Minh họa"])
        if conclusion:
            scope.append(["Kết luận", _CONCLUSION[conclusion]])
        for warning in model.source.warnings:
            scope.append(["Cảnh báo", warning])
        for row in scope:
            for cell in row:
                cell.alignment = Alignment(wrap_text=True, vertical="top")
                if cell.data_type == "f":
                    cell.data_type = "s"
    if outcomes is not None:
        coverage = workbook.create_sheet("Độ phủ luật")
        coverage.append(["Luật", "Trạng thái", "Số phát hiện", "Lý do"])
        for cell in coverage[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="18516B")
        for o in outcomes:
            coverage.append([o.rule_id, _STATUS[o.status], o.findings, o.reason])
        for i, width in enumerate((16, 20, 14, 70), 1):
            coverage.column_dimensions[get_column_letter(i)].width = width
        for row in coverage:
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    if legal is not None:
        sheet = workbook.create_sheet("Văn bản viện dẫn")
        sheet.append([f"{legal.message} Tra hiệu lực tại ngày {legal.at_date:%d/%m/%Y}."])
        sheet.append(["Nguồn chữ", legal.source or "Dự án chưa có bản vẽ chứa chữ"])
        sheet.append(["Văn bản", "Nơi nhắc đến", "Hiệu lực", "Văn bản hiện hành", "Diễn giải"])
        for cell in sheet[3]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="18516B")
        for reference in (*legal.cited, *legal.rule_basis):
            sheet.append([reference.key, "; ".join(reference.places), VALIDITY[reference.status],
                          reference.current_key or "", reference.message])
        sheet.append([])
        sheet.append(["Chưa kiểm"])
        for note in legal.not_checked:
            sheet.append([note])
        for i, width in enumerate((30, 50, 24, 26, 70), 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for row in sheet:
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    if dossier is not None and dossier.version is not None:
        sheet = workbook.create_sheet("Danh mục hồ sơ")
        sheet.append([dossier.message])
        sheet.append(["Giai đoạn", "Giấy tờ, bước", "Yêu cầu", "Tình trạng", "Ghi chú", "Căn cứ"])
        for cell in sheet[2]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill("solid", fgColor="18516B")
        for item in dossier.items:
            sheet.append([item.stage, item.title, NEED_TEXT[item.need], MARK_TEXT[item.state], item.user_note,
                          "; ".join(f"{c.at}, {c.doc}, trang {c.page}" for c in item.cites)])
        for g in dossier.grades.items if dossier.grades else []:
            sheet.append(["Cấp công trình", g.name, g.grade_text, "", " ".join((*g.reasons, *g.notes)),
                          f"{g.at}, {dossier.grades.doc}, trang {', '.join(map(str, g.pages))}. {dossier.grades.note}"])
        for note in (*dossier.warnings, *(f"Chưa có căn cứ trong kho. {n}" for n in dossier.no_basis)):
            sheet.append([note])
        for i, width in enumerate((22, 60, 18, 18, 40, 60), 1):
            sheet.column_dimensions[get_column_letter(i)].width = width
        for row in sheet:
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
