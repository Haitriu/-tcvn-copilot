"""Compare two synthetic traffic tables; never used by the app or simulator."""

import argparse
import csv
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from statistics import mean

ROOT = Path(__file__).resolve().parent
NETWORK_REVISION = "synthetic-junction-r1"
SPLIT_BY_DAY = {"2099-01-05": "calibration", "2099-01-12": "holdout"}
HEADER = ["network_revision", "interval_start", "entry", "exit", "vehicle_class", "count"]


def read_counts(path):
    counts = {}
    with path.open(encoding="utf-8", newline="") as stream:
        reader = csv.reader(stream, strict=True)
        if next(reader, None) != HEADER:
            raise ValueError("Sai danh sách cột")
        for line, row in enumerate(reader, 2):
            if len(row) != len(HEADER):
                raise ValueError(f"Dòng {line}: sai số cột")
            revision, time, entry, exit_arm, class_name, count = row
            if revision != NETWORK_REVISION:
                raise ValueError(f"Dòng {line}: Sai phiên bản mạng")
            try:
                stamp = datetime.fromisoformat(time)
            except ValueError as error:
                raise ValueError(f"Dòng {line}: Khoảng giờ không hợp lệ") from error
            if (
                stamp.isoformat() != time or stamp.utcoffset() != timedelta(hours=7)
                or stamp.minute % 15 or stamp.second or stamp.microsecond
            ):
                raise ValueError(f"Dòng {line}: Khoảng giờ phải ở mốc 15 phút, múi giờ +07:00")
            if stamp.date().isoformat() not in SPLIT_BY_DAY:
                raise ValueError(f"Dòng {line}: Ngày ngoài danh mục diễn tập")
            if any(not re.fullmatch(r"[a-z][a-z0-9_]*", part) for part in (entry, exit_arm, class_name)):
                raise ValueError(f"Dòng {line}: sai mã hướng hoặc loại xe")
            key = (time, entry, exit_arm, class_name)
            if key in counts:
                raise ValueError(f"Dòng {line}: Trùng khóa khoảng giờ, hướng và loại xe")
            if count and not re.fullmatch("[0-9]+", count):
                raise ValueError(f"Dòng {line}: Số đếm phải trống hoặc là số nguyên không âm")
            counts[key] = int(count) if count else None
    return counts


def compare_counts(observed, simulated):
    rows = []
    for key in sorted(observed.keys() | simulated.keys()):
        time, entry, exit_arm, class_name = key
        actual = observed.get(key)
        model = simulated.get(key)
        rows.append({
            "interval_start": time, "entry": entry, "exit": exit_arm, "vehicle_class": class_name,
            "split": SPLIT_BY_DAY[time[:10]], "observed": actual, "simulated": model,
            "delta": model - actual if actual is not None and model is not None else None,
        })
    scores = {}
    for split in ("calibration", "holdout"):
        section = [row for row in rows if row["split"] == split]
        errors = [abs(row["delta"]) for row in section if row["delta"] is not None]
        scores[split] = {
            "matched": len(errors),
            "missing_observed": sum(row["observed"] is None for row in section),
            "missing_simulated": sum(row["simulated"] is None for row in section),
            "mae": float(mean(errors)) if errors else None,
        }
    return {"synthetic": True, "network_revision": NETWORK_REVISION, "splits": scores, "rows": rows}


def main():
    cli = argparse.ArgumentParser(description="Đối chiếu số đếm giả, không hiệu chỉnh mô hình thật.")
    cli.add_argument("--observed", type=Path, default=ROOT / "observed.csv")
    cli.add_argument("--simulated", type=Path, default=ROOT / "simulated.csv")
    options = cli.parse_args()
    try:
        report = compare_counts(read_counts(options.observed), read_counts(options.simulated))
    except (OSError, ValueError, csv.Error) as error:
        cli.exit(2, f"Không tạo báo cáo: {error}\n")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
