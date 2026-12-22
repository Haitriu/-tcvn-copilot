"""Trần khối lượng tính trước và thời hạn khi chạy cho POST /traffic/estimate.

Đây là giới hạn bảo vệ máy chủ, không phải thông số kỹ thuật giao thông. Trần khối lượng chặn ngay yêu cầu chắc
chắn quá nặng; thời hạn chặn phần còn lại, vì số vòng thực tế thường ít hơn nhiều so với số vòng tối đa đã khai.
"""

from time import monotonic

from app.traffic.formulas import TrafficInputError, decimal_comma

TIME_LIMIT_S = 8.0
MAX_WORK = 3_000_000_000  # đơn vị: lượt tính trên một cạnh hoặc hướng rẽ, theo số vòng tối đa
MAX_TURNS = 20_000
LINE_SEARCH_EVALUATIONS = 60  # số lần chia đôi khi tìm bước Frank–Wolfe


class Deadline:
    """Thời hạn chung cho cả hai kịch bản của một yêu cầu."""

    def __init__(self) -> None:
        self.limit_s = TIME_LIMIT_S
        self._end = monotonic() + self.limit_s

    def check(self) -> None:
        if monotonic() > self._end:
            raise TrafficInputError(
                f"Tính quá thời hạn {decimal_comma(self.limit_s)} giây nên đã dừng, không có kết quả. Hãy thu nhỏ "
                "mạng, gộp bớt cặp vào–ra, giảm max_iterations hoặc signal_iterations, hoặc nới relative_gap."
            )


def check_turn_count(count: int) -> None:
    if count > MAX_TURNS:
        raise TrafficInputError(
            f"Mạng có hơn {MAX_TURNS} hướng rẽ (kể cả hướng rẽ mặc định tại nút không khai báo connections), vượt "
            "giới hạn tính. Hãy thu nhỏ mạng hoặc khai báo rõ hướng rẽ được phép."
        )


def check_workload(sizes: list[int], origins: int, max_iterations: int, signal_rounds: int) -> None:
    """Chặn trước khi chạy; `sizes` là số cạnh cộng số hướng rẽ của từng kịch bản."""
    per_iteration = LINE_SEARCH_EVALUATIONS + 2 + origins
    work = sum(sizes) * per_iteration * max_iterations * signal_rounds
    if work > MAX_WORK:
        raise TrafficInputError(
            f"Khối lượng tính vượt giới hạn khoảng {work / MAX_WORK:.1f} lần (mạng {max(sizes)} cạnh và hướng rẽ, "
            f"{origins} điểm vào, tối đa {max_iterations} vòng phân bổ × {signal_rounds} lần tính lại đèn × 2 kịch "
            "bản). Hãy thu nhỏ mạng, giảm max_iterations hoặc giảm signal_iterations."
        )
