"""Đọc chữ trên trang quét rồi đặt lại đúng chỗ trong một PDF trắng, để các bộ đọc bảng số dùng như PDF có chữ.

Số nhận dạng có thể sai, nên chỗ nào không rõ thì ghi `UNREADABLE` thay vì bỏ qua, và nơi dùng phải kiểm chéo.
"""

import os
import re
import subprocess
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from itertools import groupby

import numpy as np
import pymupdf
from app.drawing.parsers.pdf import PdfBusyError, PdfPlanError, _guarded, _plain, is_image
from app.drawing.parsers.pdf_profile import UNREADABLE
from app.ingest.ocr import available
from scipy import ndimage

_DPI = 300
_MOST_PIXELS = 40_000_000
_LONGEST = 12_000
_A3 = 1191  # điểm, cạnh dài
_SECONDS = 30  # cho mỗi lần đọc chữ
_SLOTS = threading.BoundedSemaphore(1)  # mỗi lúc một trang quét, để máy nhỏ còn phục vụ việc khác
_SURE = 50  # độ tin cậy của Tesseract, thang 100
_DOUBT = 90  # số có độ tin cậy dưới mức này thì cắt riêng ra đọc lại
_FIGURE = re.compile(r"[+-]?\d{1,5}([.,]\d{1,4})?|(KM)?\s*\d{1,4}\s*\+\s*\d{1,3}([.,]\d+)?")
_FIGURES_ONLY = "tessedit_char_whitelist=0123456789.,+-xKkm"
_LEVEL = re.compile(r"-?\d{1,5}(?:[.,]\d{1,4})?")
_EDGE_DIRT = "|_'\"‘’“”`~:;°"


@dataclass(frozen=True)
class _Seen:
    text: str
    box: tuple[float, float, float, float]  # điểm ảnh, y xuống
    sure: float
    line: tuple[int, int, int]

    @property
    def height(self) -> float:
        return self.box[3] - self.box[1]


def with_scanned_text[T](data: bytes, page: int | None, read: Callable[[bytes, int], T], *, upright: bool) -> T:
    """Đọc chữ ở một trang quét rồi gọi `read` với PDF chỉ có chữ. `upright`: đọc cả số viết dọc."""
    if not available():
        raise PdfPlanError("Trang này là bản quét và máy chủ chưa cài bộ đọc chữ trong ảnh. Hãy nhập bằng tay.")
    if not _SLOTS.acquire(timeout=_SECONDS):
        raise PdfBusyError("Máy chủ đang đọc bản quét khác. Hãy thử lại sau ít giây.")
    try:
        reply = _guarded(data, {"scan": True, "page": page})
        head, _, image = reply.partition(b"\n")
        number, zoom = head.split()
        rebuilt = _rebuild(image, None if is_image(data) else float(zoom), int(number), upright)
    finally:
        _SLOTS.release()
    return read(rebuilt, int(number))


def is_scanned(page: pymupdf.Page) -> bool:
    """Trang gần như chỉ là một tấm hình, có thể kèm vài chữ của máy quét."""
    area = abs(page.rect)
    return any(abs(pymupdf.Rect(i["bbox"]) & page.rect) > 0.5 * area for i in page.get_image_info())


def clean_image(page: pymupdf.Page) -> bytes:
    """Chạy trong tiến trình con: số trang, độ phóng, rồi ảnh xám đã dựng thẳng, nền trắng đều."""
    width, height = page.rect.width, page.rect.height
    longest = max(width, height, 1)
    real = max((max(i["width"], i["height"]) for i in page.get_image_info()), default=0) / longest
    zoom = min(_DPI / 72, 2 * real or _DPI / 72, _LONGEST / longest, (_MOST_PIXELS / max(width * height, 1)) ** 0.5)
    small = _gray(page, min(zoom, 1600 / longest), 0)
    image = _gray(page, zoom, _tilt(_flatten(small, 0.5) < 128))
    image = _without_rules(_flatten(image, 0.8))
    pix = pymupdf.Pixmap(pymupdf.csGRAY, image.shape[1], image.shape[0], image.tobytes(), False)
    pix.set_dpi(_DPI, _DPI)
    return f"{page.number + 1} {zoom}\n".encode() + pix.tobytes("png")


def _gray(page: pymupdf.Page, zoom: float, turn: float) -> np.ndarray:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom).prerotate(turn), colorspace=pymupdf.csGRAY, alpha=False)
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width].copy()


def _flatten(image: np.ndarray, blur: float) -> np.ndarray:
    """Bỏ bóng tối và ngả màu của giấy, làm dịu hạt nhiễu. Làm theo dải để không tốn bộ nhớ."""
    rough = ndimage.maximum_filter(ndimage.gaussian_filter(image[::8, ::8].astype(np.float32), 1), 13)
    across = np.minimum(np.arange(image.shape[1]) // 8, rough.shape[1] - 1)
    out = np.empty_like(image)
    for top in range(0, image.shape[0], 1024):
        low, high = max(0, top - 8), min(image.shape[0], top + 1032)
        paper = rough[np.minimum(np.arange(low, high) // 8, rough.shape[0] - 1)][:, across]
        band = ndimage.gaussian_filter(image[low:high].astype(np.float32) / np.maximum(paper, 1), blur)
        band = np.clip((band - 0.24) / 0.55 * 255, 0, 255).astype(np.uint8)
        out[top : top + 1024] = band[top - low : top - low + 1024]
    return out


def _without_rules(image: np.ndarray) -> np.ndarray:
    """Xóa đường kẻ bảng và vạch kích thước, vì số nằm sát vạch hay bị đọc dính vào vạch. Nét chữ ngắn hơn nhiều."""
    long = max(*image.shape, 1500) // 50  # khoảng 8 mm trên tờ A3; ảnh chụp không cho biết khổ giấy nên tính theo ảnh
    clean = image.copy()
    for lying, out in ((image, clean), (image.T, clean.T)):
        for top in range(0, lying.shape[0], 512):
            low = max(0, top - 16)
            dark = lying[low : top + 528] < 215  # nét mảnh nằm giữa hai hàng điểm ảnh chỉ còn xám nhạt
            # Đường kẻ còn hơi nghiêng nên cho phép lệch một điểm ảnh và đứt vài điểm ảnh; mảng đen dày thì không phải đường kẻ.
            rule = _runs(ndimage.maximum_filter(dark, (3, 7)), long + 6) & ~_runs(dark.T, 14).T
            part = slice(top - low, top - low + 512)
            out[top : top + 512][rule[part]] = 255
    return clean


def _runs(dark: np.ndarray, least: int) -> np.ndarray:
    """Các đoạn ngang tối liền nhau dài ít nhất `least` điểm ảnh."""
    padded = np.zeros((dark.shape[0], dark.shape[1] + 1), np.int8)  # cột trống ngăn hai hàng nối vào nhau
    padded[:, :-1] = dark
    step = np.diff(padded.ravel(), prepend=0, append=0)
    first, last = np.flatnonzero(step == 1), np.flatnonzero(step == -1)
    keep = last - first >= least
    marks = np.zeros(padded.size + 1, np.int8)
    marks[first[keep]] = 1
    marks[last[keep]] = -1
    return np.cumsum(marks[:-1], dtype=np.int8).reshape(padded.shape)[:, :-1].astype(bool)


def _tilt(dark: np.ndarray) -> float:
    """Góc cần xoay (độ) để các hàng ngang thẳng nhất."""
    y, x = np.nonzero(dark)
    if len(y) < 200:
        return 0.0
    if len(y) > 200_000:
        pick = np.linspace(0, len(y) - 1, 200_000).astype(int)
        y, x = y[pick], x[pick]

    def sharp(angle: float) -> float:
        rows = np.bincount((y - x * np.tan(np.radians(angle)) + dark.shape[1]).astype(int))
        return float(np.sum(rows.astype(float) ** 2))

    best = max(np.arange(-4, 4.01, 0.25), key=sharp)
    best = max(best + np.arange(-0.25, 0.26, 0.05), key=sharp)
    return -float(best) if abs(best) >= 0.05 else 0.0


def _tesseract(image: np.ndarray, language: str, layout: str = "11", *settings: str) -> list[_Seen]:
    pix = pymupdf.Pixmap(pymupdf.csGRAY, image.shape[1], image.shape[0], np.ascontiguousarray(image).tobytes(), False)
    pix.set_dpi(_DPI, _DPI)
    options = [part for setting in settings for part in ("-c", setting)]
    try:
        done = subprocess.run(
            ["tesseract", "stdin", "stdout", "-l", language, "--psm", layout, *options, "tsv"], input=pix.tobytes("png"),
            capture_output=True, timeout=_SECONDS, check=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
        )  # fmt: skip
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError, OSError) as exc:
        raise PdfPlanError("Không đọc được chữ trên bản quét này. Hãy nhập bằng tay.") from exc
    seen = []
    for row in done.stdout.decode("utf-8", "replace").splitlines()[1:]:
        cells = row.split("\t")
        if len(cells) == 12 and cells[11].strip():
            block, paragraph, line = (int(v) for v in cells[2:5])
            x, y, w, h = (float(v) for v in cells[6:10])
            seen.append(_Seen(cells[11].strip(), (x, y, x + w, y + h), float(cells[10]), (block, paragraph, line)))
    return seen


def _rebuild(png: bytes, zoom: float | None, number: int, upright: bool) -> bytes:
    pix = pymupdf.Pixmap(png)
    zoom = zoom or max(pix.width, pix.height) / _A3  # ảnh chụp không cho biết khổ giấy
    image = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : pix.width]
    image, level = _right_way_up(image)
    level = _joined(level, split_figures_only=True)
    level = _again(image, level, lambda w: w.sure < _DOUBT and bool(re.search(r"\d", w.text)))
    # Số chưa chắc vẫn giữ: bỏ đi thì dãy kích thước thiếu một dải mà không ai biết. Chữ chưa chắc cũng giữ nếu ra chữ.
    level = [w for w in level if w.sure >= _SURE or _FIGURE.fullmatch(_plain(w.text)) or re.fullmatch(r"[^\W\d_]{2,}", w.text)]
    standing: list[_Seen] = []
    if upright:
        # Số viết dọc đọc từ dưới lên; xoay ảnh theo chiều kim đồng hồ thì chúng nằm ngang.
        words = [w for w in level if w.sure >= 80 and ("=" in w.text or len(re.findall(r"[^\W\d_]", w.text)) >= 2)]
        standing = [w for w in _standing(image) if not any(_overlap(w.box, other.box) for other in words)]
        # Chữ nằm ngang đọc nhầm từ các số viết dọc.
        level = [w for w in level if w in words or not any(_overlap(w.box, s.box) for s in standing)]
    height, width = image.shape
    with pymupdf.open() as doc:
        for _ in range(number):
            page = doc.new_page(width=width / zoom, height=height / zoom)
        for text, box in _phrases(level):
            _write(page, text, [v / zoom for v in box], 0)
        for w in standing:
            _write(page, w.text, [v / zoom for v in w.box], 90)
        return doc.tobytes()


def _right_way_up(image: np.ndarray) -> tuple[np.ndarray, list[_Seen]]:
    """Tờ giấy có thể được quét xoay ngang hoặc ngược: chọn chiều đọc được nhiều chữ nhất."""

    def letters(seen: list[_Seen]) -> int:
        return sum(len(w.text) for w in seen if w.sure >= 70 and re.fullmatch(r"[^\W\d_]{3,}", w.text))

    best = image, _tesseract(image, "vie")
    if letters(best[1]) >= 12:
        return best
    for turns in (1, 3, 2):
        turned = np.rot90(image, turns)
        seen = _tesseract(turned, "vie")
        if letters(seen) > max(12, 2 * letters(best[1])):
            best = turned, seen
    return best


def _standing(image: np.ndarray) -> list[_Seen]:
    lying = np.rot90(image, -1)
    seen = _joined(_tesseract(lying, "eng"))
    seen = _again(lying, seen, lambda w: w.sure < _DOUBT or not _FIGURE.fullmatch(_plain(w.text)))
    seen = [_signed(lying, w) for w in seen]
    good = [w for w in seen if w.sure >= _SURE and _FIGURE.fullmatch(_plain(w.text))]
    if len(good) < 3:
        return []
    tall = float(np.median([w.height for w in good]))
    height = image.shape[0]
    out = []
    for w in seen:
        if not 0.7 * tall <= w.height <= 1.8 * tall or w.box[2] - w.box[0] < 0.7 * tall:
            continue
        a, b, c, d = w.box
        name = w.sure >= _SURE and re.fullmatch(r"\w{1,8}", w.text) and re.search(r"[^\W\d]", w.text)
        text = w.text if w in good or name else UNREADABLE
        out.append(_Seen(text, (b, height - c, d, height - a), w.sure, w.line))
    return out


def _again(image: np.ndarray, seen: list[_Seen], doubtful: Callable[[_Seen], bool]) -> list[_Seen]:
    """Cắt riêng từng chỗ chưa chắc, xếp thành một cột rồi đọc lại, chỉ cho phép chữ số và dấu."""
    picked = [i for i, w in enumerate(seen) if doubtful(w) and 8 <= w.height <= 200 and w.box[2] - w.box[0] < 12 * w.height]
    if not picked:
        return seen
    crops, boxes = [], []
    for i in picked:
        x0, y0, x1, y1 = (int(v) for v in seen[i].box)
        edge = round(0.25 * (y1 - y0))
        left, above = max(0, x0 - edge), max(0, y0 - edge)
        crop, (a, b, c, d) = _without_dashes(image[above : y1 + edge, left : x1 + edge])
        crops.append(crop)
        boxes.append((float(left + a), float(above + b), float(left + c), float(above + d)))
    gap = 40
    column = np.full((sum(c.shape[0] + gap for c in crops) + gap, max(c.shape[1] for c in crops) + 2 * gap), 255, np.uint8)
    top, places = gap, []
    for c in crops:
        column[top : top + c.shape[0], gap : gap + c.shape[1]] = c
        places.append((top, top + c.shape[0]))
        top += c.shape[0] + gap
    found = _joined(_tesseract(column, "eng", "6", _FIGURES_ONLY))
    out = list(seen)
    for i, (low, high), box, crop in zip(picked, places, boxes, crops, strict=True):
        inside = [w for w in found if low <= (w.box[1] + w.box[3]) / 2 <= high]
        if len(inside) != 1 or not _FIGURE.fullmatch(_plain(inside[0].text)):
            continue
        old, new = seen[i], inside[0]
        # Dấu trừ đã bị xóa cùng các mẩu vạch trước khi đọc lại, nên chỉ so chữ số; `_signed` xét dấu trên ảnh gốc.
        old = _Seen(old.text.lstrip("-"), old.box, old.sure, old.line) if _LEVEL.fullmatch(old.text) else old
        if _FIGURE.fullmatch(_plain(old.text)) and _digits(old.text) != _digits(new.text):
            # Hai lần đọc ra hai số khác nhau: đọc lần thứ ba, phải có hai lần giống nhau mới tin.
            third = "".join(w.text for w in _tesseract(np.pad(crop, gap, constant_values=255), "eng", "7", _FIGURES_ONLY))
            text = next((w.text for w in (old, new) if _digits(w.text) == _digits(third)), UNREADABLE)
            out[i] = _Seen(text, box, new.sure, old.line)
        elif new.sure >= max(_SURE, old.sure):
            out[i] = _Seen(new.text, box, new.sure, old.line)
    return out


def _signed(image: np.ndarray, w: _Seen) -> _Seen:
    """Tesseract hay bỏ sót dấu trừ dù rất chắc về chữ số, nên tìm nét ngang ngắn ngay trước chữ số đầu trên ảnh."""
    if not _LEVEL.fullmatch(w.text):
        return w
    x0, y0, x1, y1 = (int(v) for v in w.box)
    tall = y1 - y0
    left = max(0, x0 - round(0.9 * tall))
    marks, _ = ndimage.label(image[y0:y1, left:x1] < 160, np.ones((3, 3)))
    parts = [(c.start, c.stop, r.start, r.stop) for r, c in ndimage.find_objects(marks)]
    first = min((a for a, _, c, d in parts if d - c >= 0.6 * tall and left + a >= x0 - 0.2 * tall), default=None)
    if first is None:
        return w
    # Nét phải ngắn, mảnh, sát chữ số và nằm giữa chiều cao; mẩu vạch bảng thường dài hơn hoặc lệch hẳn.
    minus = any(
        0.15 * tall <= b - a <= 0.6 * tall and d - c <= 0.3 * tall and b - a > 1.3 * (d - c)
        and 0 <= first - b <= 0.35 * tall and 0.35 * tall <= (c + d) / 2 <= 0.8 * tall
        for a, b, c, d in parts
    )  # fmt: skip
    return _Seen(("-" if minus else "") + w.text.lstrip("-"), w.box, w.sure, w.line)


def _digits(text: str) -> str:
    return text.replace(",", ".").replace(" ", "")


def _without_dashes(crop: np.ndarray) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """Xóa mẩu vạch ngang còn sót cạnh số, trả thêm khung ôm sát phần còn lại để số nằm đúng hàng."""
    crop = crop.copy()
    marks, _ = ndimage.label(crop < 200, np.ones((3, 3)))
    kept = np.zeros(crop.shape, bool)
    for n, (rows, columns) in enumerate(ndimage.find_objects(marks), 1):
        high, wide = rows.stop - rows.start, columns.stop - columns.start
        here = marks[rows, columns] == n
        if wide > 2 * high and high < 0.2 * crop.shape[0]:
            crop[rows, columns][here] = 255
        elif high >= 0.25 * crop.shape[0]:
            kept[rows, columns] |= here
    y, x = np.nonzero(kept)
    if not len(y):
        return crop, (0, 0, crop.shape[1], crop.shape[0])
    return crop, (int(x.min()), int(y.min()), int(x.max()) + 1, int(y.max()) + 1)


def _joined(seen: list[_Seen], split_figures_only: bool = False) -> list[_Seen]:
    """Bỏ vết bẩn ở rìa, ghép các mảnh của cùng một số ("Km0 +", "020.00")."""
    out: list[_Seen] = []
    for w in seen:
        text = w.text if split_figures_only else w.text.strip(_EDGE_DIRT)
        if not text:
            continue
        last = out[-1] if out else None
        if last and last.line == w.line and -2 <= w.box[0] - last.box[2] < 0.5 * w.height and (
            not split_figures_only or re.match(r"[.,]\d", text) or re.search(r"\d[.,]$", last.text)
        ):
            box = (last.box[0], min(last.box[1], w.box[1]), w.box[2], max(last.box[3], w.box[3]))
            out[-1] = _Seen(last.text + text, box, min(last.sure, w.sure), w.line)
        else:
            out.append(_Seen(text, w.box, w.sure, w.line))
    return out


def _phrases(seen: list[_Seen]) -> list[tuple[str, tuple[float, float, float, float]]]:
    """Ghép các chữ liền nhau trên cùng dòng; cách xa thì là hai cụm khác nhau. Số thì để riêng từng số."""
    out = []
    for _, group in groupby(seen, key=lambda w: w.line):
        run: list[_Seen] = []
        for w in [*group, None]:
            if run and (w is None or w.box[0] - run[-1].box[2] > 1.2 * max(w.height, run[-1].height)):
                boxes = np.array([r.box for r in run])
                box = (*boxes[:, :2].min(axis=0), *boxes[:, 2:].max(axis=0))
                out.append((" ".join(r.text for r in run), tuple(float(v) for v in box)))
                run = []
            if w:
                run.append(w)
    return out


def _overlap(a: tuple, b: tuple) -> bool:
    """Phần chung chiếm hơn ba phần mười khung nhỏ hơn."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    small = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w > 0 and h > 0 and w * h > 0.3 * small


def _write(page: pymupdf.Page, text: str, box: list[float], turn: int) -> None:
    """Đặt chữ sao cho tâm trùng tâm khung trên ảnh. Phông có sẵn không đủ dấu tiếng Việt nên bỏ dấu."""
    text = "".join(c for c in unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D")) if not unicodedata.combining(c))
    x0, y0, x1, y1 = box
    size = max((x1 - x0) if turn else (y1 - y0), 2) / 0.72  # khung Tesseract ôm sát chữ số
    long = pymupdf.get_text_length(text, "helv", size)
    if turn:
        at = (x1, (y0 + y1 + long) / 2)
    else:
        at = ((x0 + x1 - long) / 2, y1)
    page.insert_text(at, text, fontname="helv", fontsize=size, rotate=turn)
