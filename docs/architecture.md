# Kiến trúc TCVN-Copilot

```
Trình duyệt (React) ──REST──> FastAPI (backend/app/api)
                                  │
         ┌────────────────────────┼──────────────────────────┐
         │                        │                          │
   auth (JWT, vai trò)     documents/ingest            qa / review
                                  │                          │
                          Job queue (DB) ──> worker.py ──────┤
                                  │                          │
                    validity (đồ thị hiệu lực)     retrieval (BM25 + vector + RRF + rerank)
                                                              │
                                                       llm (LLMProvider: Claude | Fake)
                                                              │
                                                   verifier trích dẫn (code)
DB: SQLite (dev) / Postgres+pgvector (prod). File: data/uploads/<sha256>.
```

## Module (`backend/app/`)
| Module | Trách nhiệm |
|---|---|
| core | `Settings`, engine/session, `Base`, tiện ích chung |
| auth | User, mật khẩu argon2, JWT access/refresh, `require_role`, rate-limit đăng nhập |
| jobs | Bảng `Job`, enqueue, `worker.py` (poll, khoá hàng, retry, trạng thái), registry handler |
| documents | Dataset/DatasetVersion, upload file theo sha256, AuditLog |
| ingest | Parse PDF/DOCX → cây Điều/Khoản/Bảng → `Chunk` |
| validity | `LegalDoc`, `Relation`, `resolve(ref, at_date)`, extractor tham chiếu |
| retrieval | `Embedder`, `VectorStore`, BM25, RRF, `Reranker`, `IndexVersion` |
| llm | `LLMProvider` (Claude, Fake), tầng model, prompt caching |
| qa | Hỏi đáp có trích dẫn + verifier |
| review | Trích thông số, rule DSL, LLM judge, `Finding`, xuất Word/Excel |
| eval | Golden set, metric, `EvalRun`, champion/challenger |
| feedback | Phản hồi người dùng → dữ liệu train |
| api | Router FastAPI, `main.py` |

## Phạm vi chỉ mục luật

Chỉ lập chỉ mục các đoạn thuộc dataset `legal_corpus` có bản ghi `DatasetFile` không mật, khớp cả phiên bản dataset và tệp lưu trữ của `SourceDocument`. Khi truy xuất, hệ thống kiểm tra lại điều kiện này cho cả chỉ mục đã tạo. Hồ sơ dự án, tài liệu mật và tài liệu thiếu liên kết nguồn đều bị loại.

## Quy tắc chống ảo giác
1. Hiệu lực văn bản: chỉ từ DB `validity`.
2. Ngưỡng số: chỉ từ rule YAML đã duyệt.
3. LLM trả trích dẫn `{chunk_id, quote}`; verifier loại trích dẫn không có nguyên văn trong chunk.
4. Không có trích dẫn hợp lệ ⇒ trả "không đủ căn cứ", không trả lời bừa.

## Tầng model LLM (cấu hình qua env)
- `LLM_MODEL_EXTRACT` = `claude-haiku-5-5` (trích xuất số liệu, rẻ)
- `LLM_MODEL_JUDGE` = `claude-sonnet-5-5` (phán định, trả lời)
- Embedding: `EMBEDDER=auto|fake|e5-small|bge-m3`. `auto` dùng e5-small (ONNX, CPU, 118 MB, `python -m app.retrieval.model_files` để tải) khi đã có tệp, không thì tra theo từ.
