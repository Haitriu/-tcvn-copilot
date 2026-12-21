"""Kiểm bộ mẫu tiếp nhận, không nhập vào pipeline hay chấm kỹ sư."""

import json
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "samples/drawing/g2-01-intake"


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def check_splits(rows):
    splits_by_project = {}
    ids = set()
    for row in rows:
        assert row["split"] in {"development", "acceptance"}
        key = (row["dossier_id"], row["revision"])
        assert key not in ids
        ids.add(key)
        assert splits_by_project.setdefault(row["project_id"], row["split"]) == row["split"]
    return ids


def test_synthetic_intake_integrity_and_splits():
    rows = read_json("manifest.json")
    assert len(check_splits(rows)) == 2
    assert {row["split"] for row in rows} == {"development", "acceptance"}
    assert {row["raw_path"] for row in rows} == {
        str(path.relative_to(ROOT)) for path in (ROOT / "raw").glob("*.txt")
    }
    for row in rows:
        assert row["source"] == "Dot / hồ sơ giả tự tạo"
        assert row["license"] == "CC0-1.0"
        assert datetime.fromisoformat(row["received_at"]).utcoffset() is not None
        assert sha256((ROOT / row["raw_path"]).read_bytes()).hexdigest() == row["sha256"]


def test_revisions_of_same_project_cannot_cross_splits():
    rows = read_json("manifest.json")
    first = rows[0]
    opposite = "acceptance" if first["split"] == "development" else "development"
    with pytest.raises(AssertionError):
        check_splits([first, {**first, "revision": "r2", "split": opposite}])


def test_independent_key_accounts_for_all_evidence_without_selecting_a_value():
    manifest = {(r["dossier_id"], r["revision"]): r for r in read_json("manifest.json")}
    answers = read_json("answer-key/expected.json")
    assert len(answers) == 2
    assert {(r["dossier_id"], r["revision"]) for r in answers} == set(manifest)
    assert {r["state"] for r in answers} == {"absent", "ambiguous"}
    prefix = "Bề rộng làn trong hồ sơ: "
    for answer in answers:
        row = manifest[(answer["dossier_id"], answer["revision"])]
        lines = (ROOT / row["raw_path"]).read_text(encoding="utf-8").splitlines()
        assert answer["field"] == "lane_width"
        assert answer["author_role"] == "Dot / diễn tập, chưa có kỹ sư xác nhận"
        assert answer["authored_on"] == "2026-12-19"
        assert answer["selected_value"] is None
        assert answer["scope"] == {"start_line": 1, "end_line": len(lines)}
        matches = [(n, line) for n, line in enumerate(lines, 1) if line.startswith(prefix)]
        assert matches == [(item["line"], item["quote"]) for item in answer["evidence"]]
        assert len(matches) == (0 if answer["state"] == "absent" else 2)
        values = set()
        for item in answer["evidence"]:
            number, unit = item["quote"].removeprefix(prefix).split()
            assert unit == item["unit"] == "m"
            assert item["value"] == str(Decimal(number.replace(",", ".")))
            values.add(item["value"])
        if matches:
            assert len(values) == 2
