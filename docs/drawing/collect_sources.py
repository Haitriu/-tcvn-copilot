"""Chạy thủ công tại máy có mạng. Chỉ nhận PDF từ kho văn bản Chính phủ."""

import argparse
import csv
import hashlib
import json
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pymupdf

REPO = Path(__file__).resolve().parents[2]
LIMIT = 80 * 1024**2


def normalize(data: bytes, raw: str, source: str) -> list[dict]:
    records = []
    with pymupdf.open(stream=data, filetype="pdf") as pdf:
        for i, page in enumerate(pdf, 1):
            text = unicodedata.normalize("NFC", page.get_text(sort=True)).strip()
            records.append(
                {
                    "raw_path": raw,
                    "page": i,
                    "source": source,
                    "text": text,
                    "status": "needs_review" if len(text) > 40 else "needs_ocr",
                }
            )
    if not records:
        raise ValueError("Tài liệu không có trang")
    return records


def collect(root: Path, sources: list[dict], client: httpx.Client) -> int:
    now = datetime.now(UTC)
    batch = now.strftime("vanban-%Y%m%dT%H%M%S%f")
    raw = root / "raw" / batch
    out = root / "normalized" / batch
    raw.mkdir(parents=True)
    out.mkdir(parents=True)
    print("Lô", batch)
    count = 0
    errors = []
    hashes = set()
    for manifest in root.glob("normalized/vanban-*/manifest.csv"):
        with manifest.open() as f:
            for item in csv.DictReader(f):
                if (root / item["raw_path"]).is_file() and (root / item["normalized_path"]).is_file():
                    hashes.add(item["raw_sha256"])
    with (out / "manifest.csv").open("x", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(
            ["raw_path", "raw_sha256", "normalized_path", "normalized_sha256", "source", "license", "received_at", "transform", "records", "status"]
        )
        for item in sources:
            url = item["url"]
            if not re.fullmatch(
                r"https://datafiles\.chinhphu\.vn/cpp/files/vbpq/[0-9]+/[0-9]+/[a-zA-Z0-9.-]+\.pdf", url
            ):
                raise ValueError("Nguồn ngoài danh sách cho phép")
            try:
                rights = item.get("license")
                if not isinstance(rights, str) or not rights.strip():
                    raise ValueError("Thiếu căn cứ quyền sử dụng")
                buf = bytearray()
                with client.stream("GET", url, follow_redirects=False) as response:
                    response.raise_for_status()
                    for chunk in response.iter_bytes(65536):
                        if len(buf) + len(chunk) > LIMIT:
                            raise ValueError("Vượt 80 MiB")
                        buf.extend(chunk)
                if not buf.startswith(b"%PDF-"):
                    raise ValueError("Không phải PDF")
                sha = hashlib.sha256(buf).hexdigest()
                if sha in hashes:
                    print("Trùng", url)
                    continue
                src = raw / (sha + ".pdf")
                dest = out / (sha + ".jsonl")
                src.write_bytes(buf)
                rows = normalize(bytes(buf), str(src.relative_to(root)), url)
                dest.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))
                writer.writerow(
                    [
                        src.relative_to(root),
                        sha,
                        dest.relative_to(root),
                        hashlib.sha256(dest.read_bytes()).hexdigest(),
                        url,
                        rights,
                        now.isoformat(),
                        "PyMuPDF, NFC, từng trang từ 1",
                        len(rows),
                        "needs_review",
                    ]
                )
                stream.flush()
                hashes.add(sha)
                count += 1
                print(
                    url,
                    len(rows),
                    "trang,",
                    sum(row["status"] == "needs_ocr" for row in rows),
                    "trang cần OCR hoặc kiểm tra",
                )
            except (httpx.HTTPError, RuntimeError, ValueError, pymupdf.FileDataError) as exc:
                errors.append({"source": item["source"], "url": url, "error": str(exc)})
                print(url, str(exc))
    (out / "errors.json").write_text(json.dumps(errors, ensure_ascii=False, indent=2))
    print(count, "tài liệu mới,", len(errors), "lỗi")
    return len(errors)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=REPO / "data/drawing/anti", help="Thư mục lưu lô")
    args = parser.parse_args()
    with httpx.Client(timeout=35) as client:
        sources = json.loads(Path(__file__).with_name("official-pdfs.json").read_text())
        raise SystemExit(int(collect(args.root, sources, client) > 0))
