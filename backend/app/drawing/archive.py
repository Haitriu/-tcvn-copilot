"""Đóng gói dữ liệu mẫu Drawing và kiểm tra các lô bàn giao."""

import argparse
import csv
import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from openpyxl import Workbook
from shapely.geometry import shape

FIELDS = [
    "raw_path",
    "raw_sha256",
    "normalized_path",
    "normalized_sha256",
    "source",
    "license",
    "received_at",
    "transform",
    "records",
    "status",
]
TAGS = {"roads": "highway", "residential": "landuse", "waterways": "waterway"}


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


AUXILIARY = {"raw": {"SOURCES.md"}, "normalized": {"manifest.csv", "comparison.xlsx"}}


def _reject_constant(name: str) -> None:
    raise ValueError(name)


def check_jsonl(path: Path) -> int:
    """Đọc tuần tự, trả số bản ghi thực. Lỗi nêu rõ tệp và số dòng."""
    seen = set()
    count = 0
    with path.open(encoding="utf-8") as stream:
        for n, line in enumerate(stream, 1):
            where = f"{path.name} dòng {n}"
            try:
                item = json.loads(line, parse_constant=_reject_constant)
            except ValueError as exc:
                raise ValueError(f"{where}: JSON hỏng hoặc có số không hữu hạn") from exc
            if not isinstance(item, dict):
                raise ValueError(f"{where}: bản ghi phải là đối tượng JSON")  # noqa: TRY004 — verify chỉ ném ValueError
            ident = item.get("osm_id", item.get("line"))
            if ident is None:
                raise ValueError(f"{where}: thiếu định danh osm_id hoặc line")
            if ident in seen:
                raise ValueError(f"{where}: trùng định danh {ident}")
            seen.add(ident)
            count += 1
    return count


def verify(root: Path, batch: str) -> int:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", batch):
        raise ValueError("Mã lô không hợp lệ")
    root = root.resolve()
    manifest = root / "normalized" / batch / "manifest.csv"
    seen = set()
    listed = {"raw": set(), "normalized": set()}
    total = 0
    with manifest.open(encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if not all((row.get(k) or "").strip() for k in FIELDS):
                raise ValueError("Thiếu thông tin nguồn")
            for key in ("raw", "normalized"):
                link = root / row[key + "_path"]
                path = link.resolve()
                if link.is_symlink() or not path.is_relative_to(root / key / batch):
                    raise ValueError(f"Đường dẫn {link.name} nằm ngoài lô hoặc là liên kết")
                if not path.is_file() or digest(path) != row[key + "_sha256"]:
                    raise ValueError(f"Sai đường dẫn hoặc SHA-256 của {path.name}")
                listed[key].add(path)
            declared = int(row["records"])
            if path in seen or declared < 1:
                raise ValueError("Trùng tệp chuẩn hóa hoặc số dòng không hợp lệ")
            seen.add(path)
            if path.suffix == ".jsonl":
                actual = check_jsonl(path)
                if actual != declared:
                    raise ValueError(f"{path.name}: khai báo {declared} bản ghi, thực tế {actual}")
            total += declared
    if not total:
        raise ValueError("Lô trống")
    for key, names in AUXILIARY.items():
        for found in (root / key / batch).rglob("*"):
            if found.is_symlink():
                raise ValueError(f"Liên kết không được phép trong lô: {found.name}")
            if found.is_file() and found not in listed[key] and found.name not in names:
                raise ValueError(f"Tệp mồ côi không có trong manifest: {found.name}")
    return total


def tables(path: Path) -> dict[str, list[dict]]:
    if path.suffix == ".geojson":
        layer = path.stem.removeprefix("osm_")
        rows = []
        ids = set()
        for i, feature in enumerate(json.loads(path.read_bytes())["features"]):
            props = feature["properties"]
            key = props["osm_id"]
            geom = shape(feature["geometry"])
            if key in ids or geom.is_empty:
                raise ValueError(f"{layer}/{key}")
            ids.add(key)
            rows.append(
                {
                    "feature_index": i,
                    "osm_id": key,
                    "category": props[TAGS[layer]],
                    "name": props.get("name", ""),
                    "crs": "EPSG:4326",
                    "valid_geometry": geom.is_valid,
                    "wkt": geom.wkt,
                }
            )
        return {layer: rows}
    result = {"thresholds": [], "conflicts": []}
    section = ""
    fields = ["condition", "speed", "value", "unit", "document", "clause", "table", "excerpt", "links"]
    for n, line in enumerate(path.read_text().splitlines(), 1):
        if line.startswith("##"):
            section = line
        if section.startswith("### 1.1.") and re.match(r"^\d+\. ", line):
            result["conflicts"].append({"line": n, "issue": line.split(". ", 1)[1]})
        if section.startswith("### 1.2.") and line.startswith("| `"):
            record = dict(zip(fields, [x.strip() for x in line.strip("|").split("|")], strict=True))
            result["thresholds"].append(dict(line=n, rule=record["condition"].split("`")[1], **record))
    return result


def build(repo: Path, root: Path, batch: str) -> int:
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", batch):
        raise ValueError("Mã lô không hợp lệ")
    if any((root / k / batch).exists() for k in ("raw", "normalized")):
        raise FileExistsError(batch)
    root.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=root) as temp:
        stage = Path(temp)
        raw = stage / "raw" / batch
        out = stage / "normalized" / batch
        raw.mkdir(parents=True)
        out.mkdir(parents=True)
        samples = repo / "samples/drawing"
        (raw / "SOURCES.md").write_bytes((samples / "SOURCES.md").read_bytes())
        book = Workbook()
        summary = book.active
        summary.title = "Nguồn"
        summary.append(FIELDS)
        stamp = datetime.now(UTC).isoformat()
        paths = [samples / f"osm_{layer}.geojson" for layer in TAGS]
        paths.append(repo / "docs/drawing/research/thresholds-raw.md")
        with (out / "manifest.csv").open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(FIELDS)
            for src in paths:
                original = raw / src.name
                original.write_bytes(src.read_bytes())
                osm = src.suffix == ".geojson"
                for name, rows in tables(original).items():
                    target = out / (name + ".jsonl")
                    sheet = book.create_sheet(name)
                    sheet.append(["raw_path", "status", *(k for k in rows[0] if k != "wkt")])
                    with target.open("w") as data:
                        for row in rows:
                            item = dict(
                                raw_path=str(original.relative_to(stage)), status="needs_review", **row
                            )
                            print(json.dumps(item, ensure_ascii=False), file=data)
                            sheet.append([v for k, v in item.items() if k != "wkt"])
                            for cell in sheet[sheet.max_row]:
                                if cell.data_type == "f":
                                    cell.data_type = "s"
                    entry = [
                        str(original.relative_to(stage)),
                        digest(original),
                        str(target.relative_to(stage)),
                        digest(target),
                        "© OpenStreetMap contributors / Overpass, Hà Nam, 15/12/2026"
                        if osm
                        else "Antigravity, tổng hợp thứ cấp 15/12/2026",
                        "ODbL 1.0" if osm else "Chưa xác định, dùng nội bộ",
                        stamp,
                        "GeoJSON → WKT, chỉ số từ 0"
                        if osm
                        else "Tách Markdown theo dòng từ 1, giữ biểu thức",
                        len(rows),
                        "needs_review",
                    ]
                    writer.writerow(entry)
                    summary.append(entry)
        for sheet in book:
            sheet.freeze_panes = "B2"
            sheet.auto_filter.ref = sheet.dimensions
            for cell in sheet[1]:
                sheet.column_dimensions[cell.column_letter].width = 32
        book.save(out / "comparison.xlsx")
        verify(stage, batch)
        for folder in (raw, out):
            dest = root / folder.parent.name
            dest.mkdir(exist_ok=True)
            folder.rename(dest / batch)
    return verify(root, batch)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["build", "verify"])
    parser.add_argument("batch")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[3]
    root = repo / "data/drawing/anti"
    print(build(repo, root, args.batch) if args.action == "build" else verify(root, args.batch))
