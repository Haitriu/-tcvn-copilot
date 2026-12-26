"""Sinh `samples/drawing/anh_nghieng_gia.jpg`: bình đồ mẫu giả A3 đặt trên bàn, chụp nghiêng bằng máy ảnh giả lập."""

from pathlib import Path

import numpy as np
import pymupdf
from scipy import ndimage

W, H, FOCAL = 2400, 1800, 2000.0  # điểm ảnh
PAPER = np.array([420.0, 297.0])  # mm
root = Path(__file__).resolve().parents[3] / "samples/drawing"

with pymupdf.open(root / "binh_do_mau_gia.pdf") as doc:
    pix = doc[0].get_pixmap(dpi=220, colorspace=pymupdf.csRGB, alpha=False)
page = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, : 3 * pix.width].astype(np.float32)
page = page.reshape(pix.height, pix.width, 3)


def turn(axis: int, degrees: float) -> np.ndarray:
    c, s = np.cos(np.radians(degrees)), np.sin(np.radians(degrees))
    m = np.eye(3)
    i, j = [k for k in range(3) if k != axis]
    m[i, i], m[i, j], m[j, i], m[j, j] = c, -s, s, c
    return m


# Máy ngả 28°, lệch ngang 14°, xoay 4°. Cột: trục ngang giấy, trục dọc giấy, tâm giấy (mm, hệ máy ảnh).
pose = turn(0, 28) @ turn(1, 14) @ turn(2, 4)
to_photo = np.diag([FOCAL, FOCAL, 1]) @ np.column_stack([pose[:, 0], pose[:, 1], [12, 8, 450]])
to_photo = np.array([[1, 0, W / 2], [0, 1, H / 2], [0, 0, 1]]) @ to_photo
corners = to_photo @ np.array([[-210, -148.5, 1], [210, -148.5, 1], [210, 148.5, 1], [-210, 148.5, 1]]).T

v, u = np.mgrid[0:H, 0:W] + 0.5
on_paper = np.linalg.inv(to_photo) @ np.stack([u.ravel(), v.ravel(), np.ones(W * H)])
x, y = (on_paper[:2] / on_paper[2]).reshape(2, H, W)
col, row = (x / PAPER[0] + 0.5) * pix.width - 0.5, (y / PAPER[1] + 0.5) * pix.height - 0.5
inside = (np.abs(x) <= PAPER[0] / 2) & (np.abs(y) <= PAPER[1] / 2)
photo = np.empty((H, W, 3), np.float32)
for k, (paper, desk) in enumerate(zip((0.95, 0.93, 0.88), (112, 78, 52), strict=True)):
    drawn = ndimage.map_coordinates(page[..., k], [row, col], order=1, mode="nearest") * paper
    photo[..., k] = np.where(inside, drawn, desk)
photo *= np.linspace(0.7, 1, W, dtype=np.float32)[None, :, None]
photo += np.random.default_rng(3).normal(0, 4, (H, W))[..., None]
shot = pymupdf.Pixmap(pymupdf.csRGB, W, H, np.clip(photo, 0, 255).astype(np.uint8).tobytes(), False)
(root / "anh_nghieng_gia.jpg").write_bytes(shot.tobytes("jpeg", jpg_quality=60))
print("Bốn góc giấy:", np.round(corners[:2] / corners[2]).T.astype(int).tolist())
