import csv
import hashlib
import importlib.util
import json
from pathlib import Path

import httpx
import pymupdf

SCRIPT = Path(__file__).resolve().parents[2] / "docs/drawing/collect_sources.py"
SPEC = importlib.util.spec_from_file_location("drawing_collect_sources", SCRIPT)
collector = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(collector)

URL = "https://datafiles.chinhphu.vn/cpp/files/vbpq/2026/1/example.pdf"


def test_offline_batch_records_rights_hashes_and_ocr(tmp_path):
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((70, 70), "A sufficiently long line of text for direct extraction.")
        pdf.new_page()
        payload = pdf.tobytes()

    source = {
        "source": "https://vanban.chinhphu.vn/?docid=1",
        "url": URL,
        "license": "Căn cứ quyền cho bộ kiểm thử",
    }
    errorsource = dict(source, url=URL.replace("example", "missing"))
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: (
                httpx.Response(200, content=payload) if str(request.url) == URL else httpx.Response(404)
            )
        )
    ) as client:
        assert collector.collect(tmp_path, [source, errorsource], client) == 1

    (manifest,) = tmp_path.glob("normalized/*/manifest.csv")
    with manifest.open(encoding="utf-8") as stream:
        (row,) = csv.DictReader(stream)
    assert row["license"] == source["license"]
    assert row["source"] == URL
    assert row["received_at"].endswith("+00:00")
    raw = tmp_path / row["raw_path"]
    normalized = tmp_path / row["normalized_path"]
    assert raw.read_bytes() == payload
    for key, path in [("raw_sha256", raw), ("normalized_sha256", normalized)]:
        assert row[key] == hashlib.sha256(path.read_bytes()).hexdigest()
    pages = [json.loads(line) for line in normalized.read_text(encoding="utf-8").splitlines()]
    assert [(entry["page"], entry["status"]) for entry in pages] == [
        (1, "needs_review"),
        (2, "needs_ocr"),
    ]
    (error,) = json.loads(manifest.with_name("errors.json").read_text(encoding="utf-8"))
    assert error["url"] == errorsource["url"]


def test_missing_rights_fails_before_download(tmp_path):
    def reject_network(request):
        raise AssertionError(f"Unexpected request: {request.url}")

    with httpx.Client(transport=httpx.MockTransport(reject_network)) as client:
        assert collector.collect(tmp_path, [{"source": "catalogue", "url": URL}], client) == 1

    (manifest,) = tmp_path.glob("normalized/*/manifest.csv")
    with manifest.open(encoding="utf-8") as stream:
        assert list(csv.DictReader(stream)) == []
    assert not list(tmp_path.glob("raw/*/*.pdf"))
