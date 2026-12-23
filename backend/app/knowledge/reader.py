"""Đọc bảng số từ CSV và XLSX. Giữ nguyên giá trị nguồn: không đổi đơn vị, không nội suy, không điền mặc định."""

import csv
import io
import math
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from itertools import zip_longest
from pathlib import PurePath
from typing import Any, BinaryIO
from zipfile import BadZipFile, ZipFile

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

Value = str | int | float | bool | None

MAX_ROWS = 50_000
MAX_COLUMNS = 200
MAX_CELLS = 1_500_000  # mọi ô đã duyệt, kể cả ô trống; dòng trống tính là một ô
MAX_XLSX_UNCOMPRESSED_BYTES = 100 * 1024 * 1024
MAX_XLSX_ENTRIES = 5_000
MAX_LISTED_CELLS = 10
_MAX_SAFE_INTEGER = 2**53  # số nguyên lớn hơn sẽ bị trình duyệt làm tròn khi đọc JSON

_PLAIN_NUMBER = re.compile(r"-?(?:0|[1-9][0-9]{0,15})(?:\.[0-9]{0,15}[1-9])?")


class UnreadableTable(ValueError):
    pass


@dataclass
class Row:
    sheet: str | None
    row_no: int  # dòng thật trong tệp, đếm từ 1, tính cả dòng tiêu đề và dòng trống
    values: dict[str, Value]


@dataclass
class Table:
    rows: list[Row] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def read_table(fileobj: BinaryIO, name: str) -> Table:
    readers = {".csv": _read_csv, ".xlsx": _read_xlsx}
    reader = readers.get(PurePath(name).suffix.lower())
    if reader is None:
        raise UnreadableTable("Chỉ nhận tệp CSV hoặc XLSX")
    table = Table()
    try:
        reader(fileobj, table)
    except UnreadableTable:
        raise
    except UnicodeDecodeError as exc:
        raise UnreadableTable("Tệp CSV phải dùng bảng mã UTF-8") from exc
    except csv.Error as exc:
        raise UnreadableTable("Tệp CSV sai định dạng (kiểm tra dấu ngoặc kép và dấu phân cách)") from exc
    except Exception as exc:  # tệp XLSX hỏng làm openpyxl ném nhiều loại lỗi khác nhau
        raise UnreadableTable("Không đọc được tệp, tệp có thể đã hỏng") from exc
    if not table.rows:
        raise UnreadableTable("Tệp không có dòng số liệu nào dưới dòng tiêu đề")
    return table


def _records(lines: Iterable[list[Value]], sheet: str | None, table: Table) -> None:
    """Dòng có chữ đầu tiên là tiêu đề; dòng trống hoàn toàn được bỏ qua nhưng vẫn được đếm."""
    where = f"Trang '{sheet}', dòng" if sheet else "Dòng"
    header: list[str | None] | None = None
    for row_no, cells in enumerate(lines, start=1):
        while cells and cells[-1] is None:
            cells.pop()
        if not cells:
            continue
        if len(cells) > MAX_COLUMNS:
            raise UnreadableTable(f"{where} {row_no}: vượt quá giới hạn {MAX_COLUMNS} cột")
        if header is None:
            header = [None if cell is None or not str(cell).strip() else str(cell) for cell in cells]
            names = [name for name in header if name is not None]
            if repeated := sorted({name for name in names if names.count(name) > 1}):
                raise UnreadableTable(f"{where} {row_no}: tên cột bị trùng: {', '.join(repeated)}")
            continue
        if len(table.rows) >= MAX_ROWS:
            raise UnreadableTable(f"Tệp vượt quá giới hạn {MAX_ROWS} dòng số liệu")
        values: dict[str, Value] = {}
        for column, (name, cell) in enumerate(zip_longest(header, cells), start=1):
            if name is not None:
                values[name] = cell
            elif cell is not None:
                raise UnreadableTable(f"{where} {row_no}: cột {get_column_letter(column)} có số liệu nhưng không có tên cột")
        table.rows.append(Row(sheet, row_no, values))


def _spend(used: int, cells: int) -> int:
    used += max(cells, 1)
    if used > MAX_CELLS:
        raise UnreadableTable(f"Tệp vượt quá giới hạn {MAX_CELLS} ô")
    return used


# --- CSV -----------------------------------------------------------------------------------------
def _csv_value(text: str) -> Value:
    """Chỉ chuyển thành số khi viết lại ra đúng chuỗi gốc; "007", "1,5", "1.50", "1e3", "NaN" giữ nguyên là chữ."""
    if "\0" in text:
        raise UnreadableTable("Tệp CSV chứa ký tự không hợp lệ")
    if text == "":
        return None
    if not _PLAIN_NUMBER.fullmatch(text):
        return text
    number = float(text) if "." in text else int(text)
    return number if str(number) == text and abs(number) <= _MAX_SAFE_INTEGER else text


def _delimiter(first_line: str) -> str:
    unquoted = re.sub(r'"[^"]*"', "", first_line)
    found = [char for char in ",;\t" if char in unquoted]
    if len(found) > 1:
        raise UnreadableTable("Không xác định được dấu phân cách của tệp CSV: đặt tên cột có dấu phân cách trong ngoặc kép")
    return found[0] if found else ","


def _read_csv(fileobj: BinaryIO, table: Table) -> None:
    text = io.TextIOWrapper(fileobj, encoding="utf-8-sig", newline="")
    try:
        delimiter = _delimiter(next((line for line in text if line.strip()), ""))
        text.seek(0)

        def lines() -> Iterator[list[Value]]:
            used = 0
            # strict: dấu ngoặc kép không đóng phải báo lỗi, không nuốt phần còn lại của tệp vào một ô.
            for cells in csv.reader(text, delimiter=delimiter, strict=True):
                used = _spend(used, len(cells))
                yield [_csv_value(cell) for cell in cells]

        _records(lines(), None, table)
    finally:
        text.detach()


# --- XLSX ----------------------------------------------------------------------------------------
def _check_archive(fileobj: BinaryIO) -> None:
    try:
        with ZipFile(fileobj) as archive:
            entries = archive.infolist()
    except BadZipFile as exc:
        raise UnreadableTable("Tệp XLSX không phải là tệp ZIP hợp lệ") from exc
    if len(entries) > MAX_XLSX_ENTRIES:
        raise UnreadableTable(f"Tệp XLSX vượt quá giới hạn số mục: {MAX_XLSX_ENTRIES}")
    if sum(entry.file_size for entry in entries) > MAX_XLSX_UNCOMPRESSED_BYTES:
        raise UnreadableTable(f"Tệp XLSX vượt quá giới hạn kích thước giải nén: {MAX_XLSX_UNCOMPRESSED_BYTES} byte")


def _xlsx_value(value: Any) -> Value:
    if isinstance(value, datetime | date | time):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, int) and abs(value) > _MAX_SAFE_INTEGER:
        return str(value)
    return None if value == "" else value


def _read_xlsx(fileobj: BinaryIO, table: Table) -> None:
    _check_archive(fileobj)
    # Đọc hai lần: một lần lấy giá trị đã lưu, một lần để biết ô nào là công thức.
    cached = load_workbook(fileobj, read_only=True, data_only=True, keep_links=False)
    formulas = load_workbook(fileobj, read_only=True, data_only=False, keep_links=False)
    used = 0
    for sheet, formula_sheet in zip(cached.worksheets, formulas.worksheets, strict=True):
        problems: dict[str, list[str]] = {}
        # Vùng dữ liệu khai trong tệp có thể sai và làm mất dòng, nên luôn đọc đến hết.
        sheet.reset_dimensions()
        formula_sheet.reset_dimensions()

        def lines(sheet: Any = sheet, formula_sheet: Any = formula_sheet,
                  problems: dict[str, list[str]] = problems) -> Iterator[list[Value]]:
            nonlocal used
            pairs = zip(sheet.iter_rows(), formula_sheet.iter_rows(), strict=True)
            for row_no, (cells, formula_cells) in enumerate(pairs, start=1):
                used = _spend(used, len(cells))
                row = []
                for column, (cell, formula) in enumerate(zip(cells, formula_cells, strict=True), start=1):
                    value, problem = _xlsx_value(cell.value), None
                    if value is None and formula.data_type == "f":
                        problem = "ô công thức không có giá trị lưu sẵn, để trống"
                    elif isinstance(value, float) and not math.isfinite(value):
                        value, problem = None, "ô có số vượt phạm vi, để trống"
                    elif cell.data_type == "e":
                        problem = "ô báo lỗi trong Excel, giữ nguyên mã lỗi"
                    if problem:
                        problems.setdefault(problem, []).append(f"{get_column_letter(column)}{row_no}")
                    row.append(value)
                yield row

        _records(lines(), sheet.title, table)
        for problem, cells in problems.items():
            more = ", …" if len(cells) > MAX_LISTED_CELLS else ""
            table.warnings.append(
                f"Trang '{sheet.title}': {len(cells)} {problem} ({', '.join(cells[:MAX_LISTED_CELLS])}{more})"
            )
