"""Sinh tệp mẫu (DOCX kiểu Nghị định, PDF kiểu TCVN) vào thư mục tạm; không chạy khi import."""

from pathlib import Path

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
FONT_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def make_decree_docx(directory: Path) -> Path:
    import docx

    d = docx.Document()
    for text in (
        "CHÍNH PHỦ", "NGHỊ ĐỊNH SỐ 10/2021/NĐ-CP", "QUẢN LÝ CHI PHÍ ĐẦU TƯ XÂY DỰNG",
        "Chương I", "QUY ĐỊNH CHUNG",
        "Điều 1. Phạm vi điều chỉnh",
        ("Nghị định này quy định về quản lý chi phí đầu tư xây dựng của các dự án sử dụng vốn ngân sách nhà nước, "
         "bao gồm tổng mức đầu tư, dự toán xây dựng, định mức và giá xây dựng, chỉ số giá xây dựng và thanh toán."),
        "Điều 2. Đối tượng áp dụng",
        ("1. Nghị định này áp dụng đối với cơ quan, tổ chức, cá nhân có liên quan đến quản lý chi phí đầu tư xây dựng "
         "của dự án sử dụng vốn ngân sách nhà nước và các nguồn vốn khác theo quy định của pháp luật."),
        "2. Khuyến khích áp dụng đối với dự án sử dụng nguồn vốn khác:",
        "a) Dự án đầu tư theo phương thức đối tác công tư, bao gồm cả hợp đồng BOT;",
        "b) Dự án sử dụng vốn tín dụng do Nhà nước bảo lãnh;",
        "đ) Dự án khác theo đề nghị của chủ đầu tư và được người quyết định đầu tư chấp thuận.",
        "Chương II", "NỘI DUNG QUẢN LÝ CHI PHÍ",
        "Điều 3. Nguyên tắc quản lý",
        "1. Quản lý chi phí phải bảo đảm mục tiêu, hiệu quả đầu tư và các yêu cầu của dự án đã được phê duyệt.",
        ("2. Chi phí đầu tư xây dựng được xác định đúng, đủ, hợp lý, phù hợp với điều kiện thực tế "
         "và yêu cầu khách quan của cơ chế thị trường; xem thêm TCVN 4054:2005."),
        "Điều 4. Hiệu lực", "Nghị định này có hiệu lực kể từ ngày ký ban hành.",
    ):
        d.add_paragraph(text)
    table = d.add_table(rows=3, cols=2)
    for r, (a, b) in enumerate((("Loại công trình", "Hệ số"), ("Đường cấp I", "1,10"), ("Đường cấp II", "1,05"))):
        table.cell(r, 0).text, table.cell(r, 1).text = a, b
    path = directory / "nghi_dinh.docx"
    d.save(str(path))
    return path


def make_tcvn_pdf(directory: Path) -> Path:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.set_auto_page_break(False)
    pdf.add_font("dv", "", FONT)
    pdf.add_font("dv", "B", FONT_BOLD)

    def new_page(number: int) -> None:
        pdf.add_page()
        pdf.set_font("dv", "", 8)
        pdf.set_xy(10, 8)
        pdf.cell(0, 5, "TCVN 4054:2005", new_x="LMARGIN", new_y="NEXT")
        pdf.set_xy(10, 285)
        pdf.cell(0, 5, str(number))
        pdf.set_xy(10, 20)
        pdf.set_font("dv", "", 10)

    def line(text: str) -> None:
        pdf.multi_cell(0, 6, text, new_x="LMARGIN", new_y="NEXT")

    new_page(1)
    for t in (
        "TIÊU CHUẨN QUỐC GIA", "TCVN 4054:2005", "ĐƯỜNG Ô TÔ - YÊU CẦU THIẾT KẾ",
        "1 Phạm vi áp dụng",
        "Tiêu chuẩn này áp dụng cho thiết kế xây dựng mới và nâng cấp đường ô tô các cấp kỹ thuật.",
        "5 Yêu cầu chung",
        "5.1 Cấp đường",
        "Cấp đường được xác định theo chức năng, lưu lượng xe thiết kế và địa hình khu vực tuyến đi qua.",
        "5.2 Mặt cắt ngang",
        "5.2.3 Bề rộng làn xe",
        "Bề rộng một làn xe tối thiểu bằng 3.5 m đối với đường cấp III trở lên theo quy định của tiêu chuẩn này",
        "và phải được kiểm tra theo điều kiện thực tế của tuyến.",
        "Bảng 3 – Tốc độ thiết kế",
    ):
        line(t)
    with pdf.table(col_widths=(60, 60)) as table:
        for row in (("Cấp đường", "Tốc độ (km/h)"), ("I", "120"), ("II", "100")):
            r = table.row()
            for cell in row:
                r.cell(cell)
    new_page(2)
    with pdf.table(col_widths=(60, 60)) as table:
        for row in (("III", "80"), ("IV", "60")):
            r = table.row()
            for cell in row:
                r.cell(cell)
    for t in ("5.3 Tầm nhìn", "Tầm nhìn tối thiểu phải bảo đảm an toàn giao thông ở mọi vị trí trên tuyến đường."):
        line(t)
    path = directory / "tcvn_4054.pdf"
    pdf.output(str(path))
    return path
