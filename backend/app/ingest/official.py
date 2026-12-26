"""Nạp văn bản pháp luật chính thức vào kho: tải, kiểm SHA-256, tách đoạn, lập chỉ mục, đo truy xuất.

Danh sách nguồn, hiệu lực và bộ câu hỏi nằm ở data/phap-ly. Chỉ mục mới chỉ hoạt động khi người chạy đồng ý.
"""

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth.models import User
from app.core.config import get_settings
from app.core.db import SessionLocal, engine, init_db
from app.documents.models import Dataset, DatasetFile, DatasetVersion, StoredFile
from app.documents.service import CORPUS, audit, draft_version, save_upload
from app.eval.runner import load_golden, run_eval
from app.ingest import ocr
from app.ingest.models import SourceDocument
from app.ingest.service import ingest_file
from app.retrieval import model_files
from app.retrieval.embed import get_embedder
from app.retrieval.index import active_index, build_index, promote_index
from app.validity.importer import import_docs_csv, import_relations_csv

DATA = Path(__file__).resolve().parents[3] / "data" / "phap-ly"
HOST = "https://datafiles.chinhphu.vn/"
LIMIT = 80 * 1024**2


def download(client: httpx.Client, url: str, sha256: str) -> bytes:
    if not url.startswith(HOST):
        raise ValueError(f"Nguồn ngoài kho văn bản Chính phủ: {url}")
    data = bytearray()
    with client.stream("GET", url, follow_redirects=False) as response:
        response.raise_for_status()
        for block in response.iter_bytes(65536):
            data.extend(block)
            if len(data) > LIMIT:
                raise ValueError(f"Tệp vượt 80 MiB: {url}")
    if hashlib.sha256(data).hexdigest() != sha256:
        raise ValueError(f"Tệp đã khác bản được kiểm trước đây, không nạp: {url}")
    return bytes(data)


def _loaded(db: Session, sha256: str, doc_number: str) -> bool:
    return db.scalar(
        select(SourceDocument.id)
        .join(StoredFile, StoredFile.id == SourceDocument.stored_file_id)
        .join(DatasetVersion, DatasetVersion.id == SourceDocument.dataset_version_id)
        .join(Dataset, Dataset.id == DatasetVersion.dataset_id)
        .where(StoredFile.sha256 == sha256, SourceDocument.doc_number == doc_number, Dataset.kind == "legal_corpus").limit(1)) is not None


def load(db: Session, client: httpx.Client, user: User, folder: Path = DATA) -> list[SourceDocument]:
    """Nạp các văn bản chưa có trong kho và cập nhật bảng hiệu lực. Trả các văn bản vừa nạp."""
    for name, load_csv in (("hieu-luc.csv", import_docs_csv), ("quan-he.csv", import_relations_csv)):
        with (folder / name).open("rb") as stream:
            report = load_csv(db, stream)
        if report.error_count:
            raise ValueError(f"{name}: {report.errors}")
    # Bản quét không có Tesseract thì chưa nạp, để lần chạy sau khi cài vẫn nạp được.
    items = json.loads((folder / "nguon.json").read_text(encoding="utf-8"))
    for item in items:
        for key in ("tables", "words"):
            if name := item.get(key):
                item[key] = json.loads((folder / name).read_text(encoding="utf-8"))
    missing = [i for i in items if not _loaded(db, i["sha256"], i["doc_number"]) and (not i.get("scan") or ocr.available())]
    # Tải hết trước khi tách chữ: máy chủ trả lỗi 400 khi kết nối bị bỏ không vài giây rồi dùng lại.
    # Nhiều quy chuẩn có thể nằm trong một tệp, nên mỗi địa chỉ chỉ tải một lần.
    files = {url: download(client, url, sha256) for url, sha256 in dict.fromkeys((i["url"], i["sha256"]) for i in missing)}
    added = []
    for item in missing:
        stored = save_upload(db, io.BytesIO(files[item["url"]]), item["url"].rsplit("/", 1)[-1], "application/pdf")
        version = draft_version(db, CORPUS, "legal_corpus", user.id)
        if db.get(DatasetFile, (version.id, stored.id)) is None:
            db.add(DatasetFile(dataset_version_id=version.id, stored_file_id=stored.id, source=item["url"],
                               license=item["license"], confidential=False))
        added.append(ingest_file(db, stored, version.id, {k: item[k] for k in ("doc_number", "doc_type", "title")},
                                 {k: item[k] for k in ("first_page", "last_page", "misreads", "tables", "words", "footnotes", "whole_pages") if k in item}))
        audit(db, user.id, "corpus.upload", "stored_file", stored.id, source=item["url"], name=stored.original_name)
        db.commit()
    return added


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kich-hoat", action="store_true", help="Dùng ngay chỉ mục mới, không hỏi lại")
    args = parser.parse_args()
    init_db(engine)
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.role == "admin").order_by(User.id))
        if user is None:
            print("Chưa có tài khoản quản trị. Hãy mở hệ thống một lần bằng bat-drawing.sh rồi chạy lại.")
            return 1
        print("Đang tải văn bản từ datafiles.chinhphu.vn. Bản quét cần vài phút để đọc chữ…")
        if not ocr.available():
            print("Máy chưa có Tesseract tiếng Việt nên bỏ qua các bản quét. Cài gói tesseract-ocr-vie rồi chạy lại để có đủ.")
        try:
            with httpx.Client(timeout=60) as client:
                added = load(db, client, user)
        except (httpx.HTTPError, ValueError) as error:
            print(f"Chưa nạp được: {error}")
            return 1
        for doc in added:
            print(f"  Đã nạp {doc.doc_number} · {doc.title} · {doc.page_count} trang")
        if get_settings().embedder == "auto" and model_files.main() != 0:
            print("Tạm thời chỉ tìm theo từ. Chạy lại lệnh này khi có mạng để tìm được theo nghĩa.")
        embedder, active = get_embedder(get_settings().embedder), active_index(db)
        if not added and active is not None and active.embedder == embedder.name:
            print("Kho đã có đủ các văn bản này.")
            return 0
        print("Đang lập chỉ mục. Tìm theo nghĩa cần vài phút…" if embedder.semantic else "Đang lập chỉ mục…")
        version = build_index(db, embedder)
        numbers = set(db.scalars(select(SourceDocument.doc_number)))
        cases = [c for c in load_golden((DATA / "cau-hoi.jsonl").read_text(encoding="utf-8"))
                 if {doc for doc, _ in c.expected} <= numbers]
        metrics = run_eval(db, version, embedder, cases).metrics
        db.commit()
        print(f"Đã lập chỉ mục {version.n_chunks} đoạn. Thử {len(cases)} câu hỏi mẫu: "
              f"{metrics['hit@5']:.0%} có đoạn đúng trong 5 kết quả đầu, MRR {metrics['mrr']:.2f}.")
        if not (args.kich_hoat or sys.stdin.isatty() and input("Dùng chỉ mục này để tra cứu? [c/K] ").strip().lower() in ("c", "có", "co")):
            print("Chưa kích hoạt. Quản trị viên có thể kích hoạt ở mục Chỉ mục & Eval trên giao diện.")
            return 0
        promote_index(db, version.id)
        audit(db, user.id, "index.promote", "index_version", version.id)
        db.commit()
        print("Đã kích hoạt. Mở mục Hỏi đáp để tra cứu.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
