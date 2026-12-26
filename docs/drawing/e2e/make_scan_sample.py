"""Sinh `samples/drawing/ban_quet_gia.jpg`: bình đồ mẫu giả in ra rồi quét lại (giấy ngả màu, sáng không đều, hạt nhiễu, nghiêng)."""

from pathlib import Path

import numpy as np
import pymupdf

DPI, TILT = 130, 1.3
root = Path(__file__).resolve().parents[3] / "samples/drawing"

with pymupdf.open(root / "binh_do_mau_gia.pdf") as doc:
    pix = doc[0].get_pixmap(matrix=pymupdf.Matrix(DPI / 72, DPI / 72).prerotate(TILT), colorspace=pymupdf.csRGB, alpha=False)
page = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : 3 * pix.width].astype(float)
page = page.reshape(pix.height, pix.width, 3)
page *= np.array([0.96, 0.92, 0.82]) * np.linspace(0.62, 1, pix.width)[None, :, None]
page += np.random.default_rng(7).normal(0, 5, page.shape[:2])[..., None]
scan = pymupdf.Pixmap(pymupdf.csRGB, pix.width, pix.height, np.clip(page, 0, 255).astype(np.uint8).tobytes(), False)
scan.set_dpi(DPI, DPI)
(root / "ban_quet_gia.jpg").write_bytes(scan.tobytes("jpeg", jpg_quality=60))
