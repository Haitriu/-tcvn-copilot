"""Trích thông số kỹ thuật từ văn bản hồ sơ bằng LLM (đầu ra JSON theo lược đồ); không phán đúng/sai ở đây."""

import re
from dataclasses import dataclass

from app.llm.base import LLMError, LLMProvider, extract_json
from app.review.rules import ParamValue, Rule

SYSTEM = """Bạn trích xuất thông số kỹ thuật từ thuyết minh thiết kế/dự toán công trình giao thông Việt Nam.
Chỉ trích những thông số có trong văn bản, KHÔNG suy đoán, KHÔNG tính toán. Dùng đúng tên thông số trong DANH SÁCH nếu khớp.
Trả về DUY NHẤT JSON: {"params": [{"param": "<tên>", "value": <số hoặc chuỗi>, "unit": "<đơn vị hoặc rỗng>", "location": "<mục/trang nếu biết>"}]}.
Giá trị số dùng dấu chấm thập phân. Nếu không có thông số nào, trả {"params": []}."""

WINDOW = 6000


def _windows(text: str) -> list[str]:
    parts, current = [], ""
    for para in text.split("\n"):
        if current and len(current) + len(para) > WINDOW:
            parts.append(current)
            current = ""
        current += para + "\n"
    if current.strip():
        parts.append(current)
    return parts


def _num(value: object) -> float | str:
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return text


@dataclass
class Extraction:
    params: list[ParamValue]
    windows: int
    failed_windows: int  # LLM lỗi hoặc trả JSON hỏng — kết quả rà soát thông số KHÔNG đầy đủ


def extract_params(llm: LLMProvider, text: str, rules: list[Rule], *, model: str) -> list[ParamValue]:
    return extract_params_report(llm, text, rules, model=model).params


def extract_params_report(llm: LLMProvider, text: str, rules: list[Rule], *, model: str) -> Extraction:
    vocab = sorted({(r.param, r.description) for r in rules}) + sorted({(k, "") for r in rules for k in (r.applies_if or {})})
    listing = "\n".join(f"- {p}: {d}" if d else f"- {p}" for p, d in vocab)
    known = {name for name, _ in vocab}
    found: list[ParamValue] = []
    windows = _windows(text)
    failed = 0
    for window in windows:
        try:
            data = extract_json(llm.generate(SYSTEM, f"DANH SÁCH THÔNG SỐ:\n{listing}\n\nVĂN BẢN:\n{window}", model=model,
                                             max_tokens=2000).text)
            for item in data.get("params", []):
                if not isinstance(item, dict) or "param" not in item or "value" not in item:
                    continue
                if known and str(item["param"]).strip() not in known:
                    continue  # chỉ nhận thông số có trong danh sách luật; loại thông số LLM tự bịa
                found.append(ParamValue(str(item["param"]).strip(), _num(item["value"]),
                                        re.sub(r"\s+", "", str(item.get("unit", ""))), str(item.get("location", ""))))
        except (LLMError, AttributeError, TypeError):
            failed += 1  # cửa sổ lỗi bỏ qua nhưng được đếm để báo cho người dùng
    return Extraction(found, len(windows), failed)
