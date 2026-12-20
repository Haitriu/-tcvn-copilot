"""Exercise the offline rehearsal through its command-line entry point."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2] / "samples/traffic/g4-02-counts"


def run(expected=0, *options):
    process = subprocess.run(
        [sys.executable, str(ROOT / "compare_counts.py"), *map(str, options)],
        capture_output=True, text=True, check=False, timeout=10,
    )
    assert process.returncode == expected, process.stderr
    return process


def test_report_keeps_zero_missing_movement_and_holdout_separate():
    result = json.loads(run().stdout)
    assert result["synthetic"] is True
    assert result["network_revision"] == "synthetic-junction-r1"
    assert result["splits"] == {
        "calibration": {"matched": 2, "missing_observed": 1, "missing_simulated": 1, "mae": 1.0},
        "holdout": {"matched": 1, "missing_observed": 0, "missing_simulated": 0, "mae": 5.0},
    }
    zero = next(row for row in result["rows"] if row["observed"] == 0)
    assert zero["simulated"] == 0 and zero["delta"] == 0
    incomplete = [row for row in result["rows"] if row["delta"] is None]
    assert len(incomplete) == 2
    assert all((row["observed"] is None) != (row["simulated"] is None) for row in incomplete)


@pytest.mark.parametrize(
    ("update", "error"),
    [
        ("duplicate", "Trùng khóa"),
        ("time", "Khoảng giờ"),
        ("date", "Ngày ngoài danh mục"),
        ("revision", "Sai phiên bản mạng"),
        ("count", "Số đếm"),
    ],
)
def test_bad_input_never_emits_a_report(tmp_path, update, error):
    original = (ROOT / "observed.csv").read_text(encoding="utf-8").splitlines()
    row = original[1]
    if update == "duplicate":
        original.append(row)
    else:
        edits = {
            "time": ("16:00", "16:01"), "date": ("2099-01-05", "2099-01-06"),
            "revision": ("synthetic-junction-r1", "synthetic-junction-r2"),
            "count": (",10", ",-5"),
        }
        old, new = edits[update]
        assert old in row
        original[1] = row.replace(old, new, 1)
    path = tmp_path / "bad.csv"
    path.write_text("\n".join(original) + "\n", encoding="utf-8")
    result = run(2, "--observed", path)
    assert result.stdout == ""
    assert error in result.stderr
