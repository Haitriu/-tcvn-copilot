"""Sinh `samples/drawing/bo_ho_so_mau_gia.pdf`: ba bản vẽ mẫu giả gộp một tệp, bình đồ nằm cuối. Không phải hồ sơ thật."""

from pathlib import Path

import pymupdf

root = Path(__file__).resolve().parents[3] / "samples/drawing"
with pymupdf.open() as doc:
    for name in ("mat_cat_mau_gia", "trac_doc_mau_gia", "binh_do_mau_gia"):
        with pymupdf.open(root / f"{name}.pdf") as part:
            doc.insert_pdf(part)
    doc.save(root / "bo_ho_so_mau_gia.pdf", garbage=4, deflate=True, no_new_id=True)
