"""REST API nghiệp vụ: nạp văn bản, hiệu lực, chỉ mục, hỏi đáp, rà soát, đánh giá, phản hồi."""

from dataclasses import asdict
from datetime import date
from os import SEEK_END
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Response, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from app.api.limits import MEBIBYTE
from app.auth.access import Curator, Owner, has_room
from app.auth.deps import require_role
from app.auth.models import User
from app.core.config import Settings, get_settings
from app.core.db import get_db
from app.documents.models import Dataset, DatasetFile, DatasetVersion, StoredFile
from app.documents.service import CORPUS, UploadTooLarge, audit, draft_version, save_upload
from app.eval.models import EvalRun
from app.feedback.models import Feedback
from app.ingest.models import Chunk, SourceDocument
from app.jobs import queue
from app.jobs.errors import visible_job_error
from app.jobs.models import Job
from app.knowledge.passages import search as technical_search
from app.qa import service as qa_service
from app.retrieval.index import active_index, promote_index
from app.retrieval.models import IndexVersion
from app.review import export
from app.review.models import Finding, ReviewRun
from app.validity.importer import InvalidCSV, import_docs_csv, import_relations_csv
from app.validity.models import LegalDoc
from app.validity.refs import normalize_ref
from app.validity.service import resolve

router = APIRouter()
Db = Annotated[Session, Depends(get_db)]
Cfg = Annotated[Settings, Depends(get_settings)]
Viewer = Annotated[User, Depends(require_role("viewer"))]
Contributor = Annotated[User, Depends(require_role("contributor"))]
Admin = Annotated[User, Depends(require_role("admin"))]
PROJECTS = "Hồ sơ dự án"


async def _store(db: Session, file: UploadFile) -> StoredFile:
    try:
        return save_upload(db, file.file, file.filename or "tep", file.content_type)
    except UploadTooLarge as exc:
        raise HTTPException(413, str(exc)) from None


# --- Kho văn bản ---------------------------------------------------------------------------------
@router.post("/corpus/upload", status_code=202, tags=["corpus"])
async def upload_document(user: Curator, db: Db, file: Annotated[UploadFile, File()], source: Annotated[str, Form(min_length=3)],
                          license: Annotated[str | None, Form()] = None, confidential: Annotated[bool, Form()] = False,
                          doc_type: Annotated[str | None, Form()] = None, doc_number: Annotated[str | None, Form()] = None) -> dict:
    stored = await _store(db, file)
    version = draft_version(db, CORPUS, "legal_corpus", user.id)
    db.add(DatasetFile(dataset_version_id=version.id, stored_file_id=stored.id, source=source, license=license,
                       confidential=confidential))
    overrides = {k: v for k, v in (("doc_type", doc_type), ("doc_number", normalize_ref(doc_number or ""))) if v}
    job = queue.enqueue(db, "ingest_document", {"stored_file_id": stored.id, "dataset_version_id": version.id,
                                                "overrides": overrides}, user.id)
    audit(db, user.id, "corpus.upload", "stored_file", stored.id, source=source, name=file.filename)
    db.commit()
    return {"job_id": job.id, "stored_file_id": stored.id}


def _corpus_documents() -> Select[tuple[SourceDocument]]:
    return (select(SourceDocument).join(DatasetVersion, DatasetVersion.id == SourceDocument.dataset_version_id)
            .join(Dataset, Dataset.id == DatasetVersion.dataset_id).where(Dataset.name == CORPUS))


@router.get("/documents", tags=["corpus"])
def list_documents(_: Viewer, db: Db) -> list[dict]:
    rows = db.scalars(_corpus_documents().order_by(SourceDocument.id.desc()))
    return [{"id": d.id, "doc_number": d.doc_number, "doc_type": d.doc_type, "title": d.title, "needs_ocr": d.needs_ocr,
             "page_count": d.page_count} for d in rows]


@router.get("/documents/{doc_id}/chunks", tags=["corpus"])
def document_chunks(doc_id: int, _: Viewer, db: Db) -> list[dict]:
    if db.scalar(_corpus_documents().with_only_columns(SourceDocument.id).where(SourceDocument.id == doc_id)) is None:
        raise HTTPException(404, "Không tìm thấy tài liệu")
    return [{"id": c.id, "label": c.label, "kind": c.kind, "text": c.text, "page_from": c.page_from}
            for c in db.scalars(select(Chunk).where(Chunk.source_document_id == doc_id).order_by(Chunk.seq))]


# --- Hiệu lực văn bản ----------------------------------------------------------------------------
@router.post("/validity/import", tags=["validity"])
def import_validity(
    user: Curator, db: Db, settings: Cfg, docs: Annotated[UploadFile | None, File()] = None,
    relations: Annotated[UploadFile | None, File()] = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, upload, importer in (("docs", docs, import_docs_csv), ("relations", relations, import_relations_csv)):
        if upload is not None:
            if upload.file.seek(0, SEEK_END) > settings.max_upload_mb * MEBIBYTE:
                raise HTTPException(413, f"Tệp CSV vượt quá giới hạn {settings.max_upload_mb} MiB")
            upload.file.seek(0)
            try:
                out[name] = asdict(importer(db, upload.file))
            except InvalidCSV as exc:
                raise HTTPException(422, str(exc)) from exc
    audit(db, user.id, "validity.import", "legal_doc", 0,
          **{name: {"created": report["created"], "errors": report["error_count"]} for name, report in out.items()})
    db.commit()
    return out


@router.get("/validity/resolve", tags=["validity"])
def resolve_ref(_: Viewer, db: Db, ref: str, at: date | None = None) -> dict:
    r = resolve(db, ref, at or date.today())
    return {"key": r.mention_key, "found": r.found, "status": r.status_at_date, "severity": r.severity, "message": r.message,
            "replaced_by_chain": r.replaced_by_chain, "current": r.current_doc_key, "amended_by": r.amended_by}


@router.get("/validity/docs", tags=["validity"])
def list_legal_docs(_: Viewer, db: Db) -> list[dict]:
    return [{"key": d.key, "title": d.title, "status": d.status, "effective_date": d.effective_date,
             "expired_date": d.expired_date, "note": d.note} for d in db.scalars(select(LegalDoc).order_by(LegalDoc.key))]


# --- Chỉ mục và đánh giá -------------------------------------------------------------------------
@router.post("/index/reindex", status_code=202, tags=["index"])
def reindex(user: Curator, db: Db) -> dict[str, int | bool]:
    job, deduplicated = queue.enqueue_reindex(db, user.id)
    result: dict[str, int | bool] = {"job_id": job.id}
    if deduplicated:
        result["deduplicated"] = True
    else:
        audit(db, user.id, "index.reindex", "job", job.id)
    db.commit()
    return result


@router.get("/index/versions", tags=["index"])
def index_versions(_: Viewer, db: Db) -> list[dict]:
    runs: dict[int, list[EvalRun]] = {}
    for run in db.scalars(select(EvalRun).order_by(EvalRun.id)):
        runs.setdefault(run.index_version_id, []).append(run)
    return [{"id": v.id, "status": v.status, "n_chunks": v.n_chunks, "embedder": v.embedder, "created_at": v.created_at,
             "eval": runs.get(v.id, [])[-1].metrics if runs.get(v.id) else None}
            for v in db.scalars(select(IndexVersion).order_by(IndexVersion.id.desc()))]


@router.post("/index/{version_id}/evaluate", status_code=202, tags=["index"])
async def evaluate_index(version_id: int, user: Curator, db: Db, golden: Annotated[UploadFile, File()],
                         k: Annotated[int, Form(ge=1, le=20)] = 5) -> dict:
    if db.get(IndexVersion, version_id) is None:
        raise HTTPException(404, "Không tìm thấy phiên bản chỉ mục")
    stored = await _store(db, golden)
    job = queue.enqueue(db, "eval_index", {"index_version_id": version_id, "golden_path": stored.path, "k": k}, user.id)
    db.commit()
    return {"job_id": job.id}


@router.post("/index/{version_id}/promote", tags=["index"])
def promote(version_id: int, user: Admin, db: Db) -> dict:
    if db.get(IndexVersion, version_id) is None:
        raise HTTPException(404, "Không tìm thấy phiên bản chỉ mục")
    promote_index(db, version_id)
    audit(db, user.id, "index.promote", "index_version", version_id)
    db.commit()
    return {"active": version_id}


@router.get("/jobs", tags=["jobs"])
def list_jobs(user: Viewer, owner: Owner, db: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50) -> list[dict]:
    query = select(Job).order_by(Job.id.desc()).limit(limit)
    if owner is not None:
        query = query.where(Job.created_by == owner)
    return [{"id": j.id, "kind": j.kind, "status": j.status, "attempts": j.attempts,
             "error": visible_job_error(j.error, admin=user.role == "admin"),
             "result": j.result, "created_at": j.created_at} for j in db.scalars(query)]


# --- Hỏi đáp -------------------------------------------------------------------------------------
class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=2000)
    at_date: date | None = None
    k: int = Field(5, ge=1, le=10)
    include_technical: bool = False


@router.post("/qa/ask", tags=["qa"])
def ask(data: AskIn, user: Viewer, db: Db, settings: Cfg) -> dict:
    answer, sources = qa_service.ask(db, settings, data.question, data.at_date, data.k, user.id)
    # Tìm sau khi đã có câu trả lời, nên tài liệu kỹ thuật không thể thành căn cứ.
    technical, technical_note = technical_search(db, data.question, data.k) if data.include_technical else ([], None)
    return {"answer": answer.answer, "grounded": answer.grounded, "confidence": answer.confidence, "model": answer.model,
            "citations": [{"chunk_id": c.chunk_id, "quote": c.quote} for c in answer.citations],
            "rejected_citations": len(answer.rejected), "sources": sources,
            "technical_sources": technical, "technical_note": technical_note}


# --- Rà soát -------------------------------------------------------------------------------------
@router.post("/reviews", status_code=202, tags=["review"], dependencies=[Depends(has_room)])
async def create_review(user: Contributor, db: Db, file: Annotated[UploadFile, File()],
                        at_date: Annotated[date | None, Form()] = None, confidential: Annotated[bool, Form()] = False) -> dict:
    stored = await _store(db, file)
    version = draft_version(db, PROJECTS, "project_file", user.id)
    job = queue.enqueue(db, "review_upload", {"stored_file_id": stored.id, "dataset_version_id": version.id,
                                              "at_date": (at_date or date.today()).isoformat(), "confidential": confidential,
                                              "user_id": user.id}, user.id)
    audit(db, user.id, "review.create", "stored_file", stored.id, name=file.filename, confidential=confidential)
    db.commit()
    return {"job_id": job.id}


@router.get("/reviews", tags=["review"])
def list_reviews(_: Viewer, owner: Owner, db: Db) -> list[dict]:
    query = select(ReviewRun).order_by(ReviewRun.id.desc()).limit(100)
    if owner is not None:
        query = query.where(ReviewRun.created_by == owner)
    return [{"id": r.id, "document_id": r.source_document_id, "at_date": r.at_date, "created_at": r.created_at, "summary": r.summary}
            for r in db.scalars(query)]


def _run_findings(db: Session, run_id: int, owner: int | None) -> tuple[ReviewRun, list[Finding]]:
    run = db.get(ReviewRun, run_id)
    if run is None or (owner is not None and run.created_by != owner):
        raise HTTPException(404, "Không tìm thấy phiên rà soát")
    order = {"error": 0, "warning": 1, "info": 2}
    found = sorted(db.scalars(select(Finding).where(Finding.run_id == run_id)), key=lambda f: (order[f.severity], f.id))
    return run, found


@router.get("/reviews/{run_id}", tags=["review"])
def get_review(run_id: int, _: Viewer, owner: Owner, db: Db) -> dict:
    run, found = _run_findings(db, run_id, owner)
    return {"id": run.id, "at_date": run.at_date, "summary": run.summary,
            "findings": [{"id": f.id, "severity": f.severity, "category": f.category, "message": f.message,
                          "evidence": f.evidence, "clause": f.clause, "location": f.location, "feedback": f.feedback}
                         for f in found]}


@router.get("/reviews/{run_id}/export", tags=["review"])
def export_review(run_id: int, _: Viewer, owner: Owner, db: Db,
                  fmt: Annotated[str, Query(pattern="^(docx|xlsx)$")] = "docx") -> Response:
    run, found = _run_findings(db, run_id, owner)
    if fmt == "docx":
        body, kind = export.to_docx(run, found), "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        body, kind = export.to_xlsx(run, found), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    return Response(body, media_type=kind, headers={"Content-Disposition": f'attachment; filename="review-{run_id}.{fmt}"'})


# --- Phản hồi ------------------------------------------------------------------------------------
class FeedbackIn(BaseModel):
    kind: str = Field(pattern="^(retrieval|finding)$")
    label: str = Field(pattern="^(positive|negative)$")
    query: str | None = Field(None, max_length=2000)
    chunk_id: int | None = None
    finding_id: int | None = None
    note: str | None = Field(None, max_length=1000)


@router.post("/feedback", status_code=201, tags=["feedback"])
def add_feedback(data: FeedbackIn, user: Viewer, owner: Owner, db: Db) -> dict:
    if data.kind == "retrieval" and (data.chunk_id is None or not data.query):
        raise HTTPException(422, "Phản hồi truy xuất cần query và chunk_id")
    if data.kind == "finding":
        finding = db.get(Finding, data.finding_id or 0)
        if finding is None:
            raise HTTPException(404, "Không tìm thấy finding")
        _run_findings(db, finding.run_id, owner)
        finding.feedback = "accepted" if data.label == "positive" else "rejected"
    row = Feedback(user_id=user.id, **data.model_dump())
    db.add(row)
    db.commit()
    return {"id": row.id}


@router.get("/stats", tags=["index"])
def stats(_: Viewer, db: Db) -> dict:
    active = active_index(db)
    return {"documents": db.query(SourceDocument).count(), "chunks": db.query(Chunk).count(),
            "legal_docs": db.query(LegalDoc).count(), "active_index": active.id if active else None}
