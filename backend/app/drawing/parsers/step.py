"""Bộ đọc tối thiểu tệp STEP văn bản (ISO 10303-21), đủ cho IFC. Tự viết, không dùng thư viện IFC.

Đọc hai bước: quét cả tệp một lần để biết mỗi thực thể nằm ở đâu, rồi chỉ phân tích tham số của thực thể
được hỏi tới. Tệp IFC thường có hàng trăm nghìn thực thể hình khối mà bộ đọc tuyến không cần.
Các biểu thức chính quy đều dùng lượng từ chiếm hữu nên thời gian quét tỉ lệ với độ dài tệp.
"""

import re
from typing import NamedTuple

MAX_BYTES = 100 * 1024 * 1024
MAX_ENTITIES = 1_500_000
MAX_DEPTH = 32


class StepError(ValueError):
    """Tệp STEP hỏng hoặc vượt giới hạn."""


class Ref(NamedTuple):
    id: int


class Enum(NamedTuple):
    value: str


class Typed(NamedTuple):
    """Giá trị có kiểu, ví dụ `IFCLENGTHMEASURE(1.5)`."""

    name: str
    value: "Value"


type Value = None | int | float | str | Ref | Enum | Typed | list[Value]

# Chú thích không đóng thì nuốt tới hết tệp, để lệnh sau đó báo lỗi ngay thay vì quét lại nhiều lần.
_COMMENT = r"/\*(?:[^*]++|\*(?!/))*+(?:\*/|\Z)"
_WS = rf"(?:\s++|{_COMMENT})*+"
# Dấu chấm phẩy trong chuỗi, trong chuỗi nhị phân và trong chú thích không kết thúc lệnh.
_BODY = rf"""(?:[^';/"]++|'[^']*+'|"[^"]*+"|{_COMMENT}|/)*+;"""
_ENTITY = re.compile(rf"{_WS}#(\d++){_WS}={_WS}([A-Za-z]\w*+)?+{_WS}(\(){_BODY}")
_STATEMENT = re.compile(rf"{_WS}([A-Za-z][\w-]*+){_BODY}")
_TOKEN = re.compile(
    rf"""{_WS}(?:
    '(?P<string>(?:[^']++|'')*+)'
    |(?P<number>[+-]?+\d++(?P<real>\.\d*+)?+(?:[Ee][+-]?+\d++)?+)
    |\#(?P<ref>\d++)
    |\.(?P<enum>[A-Za-z_]\w*+)\.
    |(?P<name>[A-Za-z_]\w*+){_WS}(?=\()
    |(?P<binary>"[^"]*+")
    |(?P<mark>[$*(),])
    )""",
    re.VERBOSE,
)
_ESCAPE = re.compile(
    r"''|\\\\|\\X2\\(?P<x2>(?:[0-9A-Fa-f]{4})*+)\\X0\\|\\X4\\(?P<x4>(?:[0-9A-Fa-f]{8})*+)\\X0\\"
    r"|\\X\\(?P<x>[0-9A-Fa-f]{2})|\\S\\(?P<s>[\x20-\x7e])|\\P(?P<page>[A-I])\\"
)


def decode_string(raw: str) -> str:
    """Nội dung giữa hai dấu nháy. Mã sai cú pháp được giữ nguyên, vì chuỗi chỉ để hiển thị."""
    page = "iso8859-1"

    def replace(match: re.Match[str]) -> str:
        nonlocal page
        kind = match.lastgroup
        if kind is None:
            return match[0][0]
        code = match[kind]
        if kind in ("x2", "x4"):
            return bytes.fromhex(code).decode("utf-16-be" if kind == "x2" else "utf-32-be", errors="replace")
        if kind == "x":
            return chr(int(code, 16))
        if kind == "s":
            return bytes([ord(code) + 128]).decode(page, errors="replace")
        page = f"iso8859-{ord(code) - ord('A') + 1}"
        return ""

    # Xuống dòng trong chuỗi chỉ là cách ngắt dòng của tệp.
    raw = raw.replace("\r", "").replace("\n", "")
    if not raw.isascii():  # trái chuẩn nhưng hay gặp: phần mềm ghi thẳng UTF-8 vào tệp
        data = raw.encode("latin-1")
        try:
            raw = data.decode("utf-8")
        except UnicodeDecodeError:
            raw = data.decode("cp1252", errors="replace")
    return _ESCAPE.sub(replace, raw)


def _parse(text: str, pos: int) -> list[Value]:
    """Phân tích một danh sách bắt đầu tại dấu `(`, không đệ quy."""
    # Mỗi tầng: (danh sách, tên kiểu nếu là giá trị có kiểu).
    stack: list[tuple[list[Value], str | None]] = []
    name: str | None = None
    expect_value = True
    while match := _TOKEN.match(text, pos):
        pos = match.end()
        kind = match.lastgroup
        token = match["mark"]
        if token == ",":
            if expect_value or not stack:
                break
            expect_value = True
            continue
        if token == ")":
            # `()` hợp lệ, `(1,)` thì không.
            if not stack or (expect_value and stack[-1][0]):
                break
            items, typed = stack.pop()
            if typed is not None and len(items) != 1:
                break
            value: Value = items if typed is None else Typed(typed, items[0])
            if not stack:
                return items
            stack[-1][0].append(value)
            expect_value = False
            continue
        if not expect_value:
            break
        if token == "(":
            if len(stack) >= MAX_DEPTH:
                raise StepError(f"Danh sách lồng quá {MAX_DEPTH} tầng.")
            stack.append(([], name))
            name = None
            continue
        if kind == "name":
            name = match["name"].upper()
            continue
        if match["string"] is not None:
            value = decode_string(match["string"])
        elif match["ref"]:
            value = Ref(_int(match["ref"]))
        elif match["enum"]:
            value = Enum(match["enum"].upper())
        elif match["binary"]:
            value = match["binary"][1:-1]
        elif match["number"]:
            number = match["number"]
            value = _int(number) if number.lstrip("+-").isdigit() else float(number)
        else:  # `$` không có giá trị, `*` giá trị suy ra từ lược đồ
            value = None
        stack[-1][0].append(value)
        expect_value = False
    raise StepError(f"Sai cú pháp STEP gần “{text[max(0, pos - 20) : pos + 20]}”.")


def _int(digits: str) -> int:
    if len(digits) > 20:
        raise StepError("Số nguyên quá dài trong tệp STEP.")
    return int(digits)


class StepFile:
    """`schema` lấy từ FILE_SCHEMA. `ids` tra theo tên thực thể viết hoa, giữ thứ tự trong tệp."""

    def __init__(self, data: bytes) -> None:
        if len(data) > MAX_BYTES:
            raise StepError(f"Tệp lớn hơn {MAX_BYTES // 1024**2} MiB. Hãy xuất riêng tim tuyến rồi tải lại.")
        # latin-1 giữ nguyên từng byte; chữ có dấu được giải mã khi đọc chuỗi.
        self._text = data.removeprefix(b"\xef\xbb\xbf").decode("latin-1")
        self._start: dict[int, int] = {}  # vị trí dấu mở ngoặc của danh sách tham số
        self._name: dict[int, str] = {}
        self._cache: dict[int, list[Value]] = {}
        self.ids: dict[str, list[int]] = {}
        self.schema = ""
        self._scan()

    def _scan(self) -> None:
        text, pos = self._text, 0
        first = _STATEMENT.match(text)
        if first is None or first[1].upper() != "ISO-10303-21":
            raise StepError("Tệp không phải STEP (thiếu dòng ISO-10303-21).")
        in_data = closed = False
        names: dict[str, str] = {}
        while True:
            if in_data and (match := _ENTITY.match(text, pos)):
                number = _int(match[1])
                if number in self._start:
                    raise StepError(f"Thực thể #{number} bị khai báo hai lần.")
                if len(self._start) >= MAX_ENTITIES:
                    raise StepError(f"Tệp có hơn {MAX_ENTITIES} thực thể. Hãy xuất riêng tim tuyến rồi tải lại.")
                name = (match[2] or "").upper()
                name = names.setdefault(name, name)
                self._start[number] = match.start(3)
                self._name[number] = name
                self.ids.setdefault(name, []).append(number)
            elif match := _STATEMENT.match(text, pos):
                keyword = match[1].upper()
                if keyword == "DATA":
                    in_data = True
                elif keyword == "ENDSEC":
                    closed |= in_data
                    in_data = False
                elif keyword == "END-ISO-10303-21":
                    break
                elif in_data:
                    raise StepError(f"Sai cú pháp STEP gần “{match[0].strip()[:40]}”.")
                elif keyword == "FILE_SCHEMA":
                    schema = _parse(text, text.index("(", match.start()))
                    if schema and isinstance(schema[0], list) and schema[0] and isinstance(schema[0][0], str):
                        self.schema = schema[0][0].upper()
            else:
                break
            pos = match.end()
        if not closed:
            where = f" sau thực thể #{next(reversed(self._start))}" if self._start else ""
            raise StepError(f"Tệp STEP bị cắt cụt hoặc sai cú pháp{where}.")

    def name(self, number: int) -> str:
        """Tên thực thể, rỗng khi không có."""
        return self._name.get(number, "")

    def args(self, number: int) -> list[Value]:
        if number not in self._cache:
            if number not in self._start:
                raise StepError(f"Tham chiếu tới thực thể #{number} không có trong tệp.")
            self._cache[number] = _parse(self._text, self._start[number])
        return self._cache[number]
