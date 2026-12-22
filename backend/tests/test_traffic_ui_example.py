"""Ví dụ giả nhúng trong giao diện Giao thông phải trùng mẫu gốc G4-03 (Docker build frontend không thấy samples/)."""

import json
from pathlib import Path

from app.traffic import estimate
from app.traffic.schemas import EstimateRequest

ROOT = Path(__file__).resolve().parents[2]
EMBEDDED = ROOT / "frontend/src/traffic/example.json"


def test_embedded_example_matches_sample():
    sample = ROOT / "samples/traffic/g4-03-estimate/request.json"
    assert EMBEDDED.read_bytes() == sample.read_bytes(), f"Chép lại {sample} vào {EMBEDDED}"


def test_embedded_example_says_it_is_synthetic_and_runs():
    body = json.loads(EMBEDDED.read_text(encoding="utf-8"))
    # model.ts nhận ra ví dụ giả qua phần đầu ghi chú này khi người dùng tải tệp lên lại.
    assert body["note"].startswith("Mẫu G4-03A")
    assert "chưa hiệu chỉnh" in body["note"]
    assert estimate(EstimateRequest.model_validate(body))["calibrated"] is False
