# TCVN-Copilot

**Mở thử bằng trình duyệt hoặc điện thoại, không cần cài gì:** xem [`DIEN_THOAI.md`](DIEN_THOAI.md).

Trợ lý AI cho kỹ sư và đơn vị thẩm tra ngành giao thông–xây dựng Việt Nam: **tra cứu tiêu chuẩn có trích dẫn** và **rà soát hồ sơ thiết kế/dự toán** đối chiếu TCVN, QCVN, Luật, Nghị định, Thông tư.

> Đây là công cụ **hỗ trợ**. Người có chuyên môn vẫn là người kết luận. Hệ thống được thiết kế để thà nói "không đủ căn cứ" còn hơn trả lời bừa.

Tài liệu đi kèm: [`docs/architecture.md`](docs/architecture.md) · [`docs/evaluation.md`](docs/evaluation.md) (đánh giá ý tưởng, rủi ro) · [`docs/data-contributor-guide.md`](docs/data-contributor-guide.md) (dành cho thành viên chỉ nạp dữ liệu) · [`AGENTS.md`](AGENTS.md) (quy ước cho AI viết code).

---

## 1. Đọc phần này trước nếu bạn dùng AI để code

**Thứ tự đọc:** README này → `AGENTS.md` → `docs/architecture.md` → mã của module bạn sửa và test tương ứng.

**Sáu nguyên tắc không được vi phạm** (mỗi nguyên tắc đều có test bảo vệ; sửa thì phải sửa cả test và giải thích vì sao):

1. **LLM không bao giờ quyết định hiệu lực văn bản hay ngưỡng số.** Hiệu lực chỉ lấy từ bảng `validity` trong DB. Ngưỡng chỉ lấy từ luật YAML đã được người duyệt. LLM chỉ trích xuất dữ liệu có cấu trúc từ văn bản tự do và phán định các điều khoản định tính, trong đó phán định luôn đi kèm trích dẫn bị kiểm tra.
2. **Mọi trích dẫn phải có nguyên văn trong đoạn nguồn.** `qa/verifier.py` loại trích dẫn không khớp (sau chuẩn hoá khoảng trắng). Không còn trích dẫn hợp lệ ⇒ trả "không đủ căn cứ".
3. **Mọi thứ bên ngoài đi qua interface có bản Fake**: LLM (`LLMProvider`), embedding (`Embedder`), reranker, lưu file. Test **không** được gọi mạng hay API thật.
4. **Chỉ mục tra cứu chỉ gồm tài liệu `legal_corpus` không đánh dấu mật.** Hồ sơ dự án đang rà soát và tài liệu mật không bao giờ vào chỉ mục (kiểm tra cả lúc xây lẫn lúc đọc, xem `retrieval/index.py: public_corpus_chunks`).
5. **Hồ sơ đánh dấu `confidential` không gửi cho LLM ngoài.** Báo cáo phải nói rõ phần nào đã bị bỏ qua (finding nhóm `coverage`). Tương tự khi LLM lỗi: báo cáo không được trông như "hồ sơ sạch".
6. **Việc chạy lâu là Job**, không chạy trong request: re-index, đánh giá, rà soát, nạp tài liệu.

Quyền: chỉ **admin** được promote chỉ mục. Job đánh giá chỉ *đề xuất* (`would_promote`).

---

## 2. Hệ thống làm gì

| Tính năng | Mô tả | Công cụ dùng |
|---|---|---|
| **Kho văn bản** | Nạp PDF/DOCX, tách theo cấu trúc Điều/Khoản/Điểm và mục đánh số kiểu TCVN, giữ bảng thành đoạn riêng | Regex/luật (xác định, miễn phí) |
| **Hiệu lực văn bản** | Số hiệu, ngày ban hành/hiệu lực, trạng thái, quan hệ thay thế/sửa đổi/bãi bỏ/hướng dẫn; tra `resolve(ref, ngày)` | Đồ thị trong DB (0 ảo giác) |
| **Hỏi đáp có trích dẫn** | Tra cứu lai, LLM trả lời kèm `{chunk_id, quote}` rồi code kiểm tra | BM25 + vector + RRF + LLM + verifier |
| **Rà soát hồ sơ** | Upload thuyết minh/dự toán → kiểm hiệu lực văn bản viện dẫn → trích thông số → so ngưỡng → phán định điều khoản định tính → báo cáo Word/Excel | DB + LLM trích xuất + luật YAML + LLM judge có verifier |
| **Đánh giá & train lại** | Golden set → `hit@k`, `mrr` → champion/challenger (chỉ đề xuất, admin duyệt); phản hồi 👍/👎 → bộ xếp hạng học được | Eval tự động + hồi quy logistic |

### Luồng rà soát một hồ sơ
```
Upload .docx/.pdf ──> job review_upload
   1. ingest: tách đoạn, lưu full_text
   2. validity: regex tìm "TCVN 4054:2005", "Nghị định 10/2021/NĐ-CP"... → tra DB tại ngày áp dụng
        → finding nhóm `validity` (hết hiệu lực / đã bị thay thế / không có trong danh mục)
   3. params: LLM (model rẻ) trích {param, value, unit, location} theo danh sách thông số có luật.
        Thông số ngoài danh sách bị loại. Cửa sổ 6000 ký tự; cửa sổ lỗi được đếm.
   4. rules: so ngưỡng bằng luật YAML (đổi đơn vị, `applies_if`) → finding nhóm `rule`
   5. judge: với câu có viện dẫn tiêu chuẩn → truy xuất đoạn → LLM phán "nhất quán / mâu thuẫn / chưa rõ"
        + trích dẫn bị verifier kiểm → finding nhóm `judge` (chỉ khi mâu thuẫn VÀ trích dẫn hợp lệ)
   6. coverage: LLM lỗi / hồ sơ mật / không thấy thông số nào → finding `coverage` nói rõ phần chưa kiểm
   → ReviewRun + Finding → xem trên web, xuất Word/Excel, người dùng chấp nhận/bác từng finding
```

---

## 3. Kiến trúc

```
Trình duyệt (React + Vite) ──REST /api──> nginx ──> FastAPI (backend/app/api)
                                                       │
        ┌──────────────────────────────────────────────┼─────────────────────────────┐
   auth (JWT, vai trò)          documents/ingest/validity/retrieval          qa / review / eval / feedback
                                                       │
                         Job queue trong DB ──> worker (python -m app.jobs.worker)
                                                       │
                                     llm.LLMProvider (Claude | gói cá nhân | Fake)
DB: SQLite (dev) / Postgres (prod).  File: data/uploads/<sha256>.  Chỉ mục: data/index/<id>/{vectors.npy, ids.json}
```

### Module (`backend/app/`)
| Module | Trách nhiệm | File chính |
|---|---|---|
| `core` | `Settings` (env), engine/session, `Base` | `config.py`, `db.py` |
| `auth` | User, argon2, JWT access/refresh có xoay vòng, vai trò, khoá đăng nhập, admin API | `security.py`, `deps.py`, `router.py`, `admin.py`, `ratelimit.py` |
| `documents` | Dataset/DatasetVersion/DatasetFile, upload lưu theo sha256, `AuditLog` | `service.py`, `models.py`, `storage.py` |
| `jobs` | Hàng đợi trong DB, worker (khoá hàng, retry, trạng thái), registry handler, che lỗi theo vai trò | `queue.py`, `worker.py`, `registry.py`, `errors.py`, `handlers.py` |
| `ingest` | Parse PDF (pdfplumber) / DOCX (python-docx) → `SourceDocument` + `Chunk`; giới hạn zip/trang | `extract.py`, `chunker.py`, `service.py` |
| `validity` | `LegalDoc`, `Relation`, `Alias`, bí danh, `resolve`, trích tham chiếu bằng regex, nhập CSV | `service.py`, `refs.py`, `importer.py` |
| `retrieval` | `Embedder` (fake/bge-m3), BM25 tiếng Việt (bỏ dấu), RRF (k=60), lọc hiệu lực, reranker, `IndexVersion` | `hybrid.py`, `index.py`, `embed.py`, `rerank.py` |
| `llm` | `LLMProvider` (Claude có prompt caching, Fake), `extract_json` chịu được văn bản thừa | `base.py`, `claude.py`, `personal.py` |
| `qa` | Hỏi đáp: prompt, parse JSON, verifier | `answer.py`, `verifier.py`, `service.py` |
| `review` | Trích thông số, luật YAML, judge, pipeline, xuất Word/Excel | `pipeline.py`, `params.py`, `rules.py`, `judge.py`, `export.py` |
| `eval` | Golden set, metric, `EvalRun`, champion/challenger | `runner.py` |
| `feedback` | Lưu phản hồi, `LearnedReranker` | `models.py`, `learned.py` |
| `api` | Router, middleware giới hạn body, handler lỗi 422 | `main.py`, `routes.py`, `limits.py` |

### Mô hình dữ liệu chính
`User` · `RefreshToken` · `LoginAttempt` · `AuditLog` · `StoredFile(sha256)` · `Dataset(name, kind)` → `DatasetVersion` → `DatasetFile(source, license, confidential)` · `SourceDocument(doc_number, doc_type, full_text, needs_ocr)` → `Chunk(label, path, kind, text, page)` · `LegalDoc(key, status, effective_date, expired_date)` · `Relation(from, relation, to)` · `IndexVersion(embedder, status, path)` · `EvalRun(metrics)` · `ReviewRun` → `Finding(severity, category, message, evidence, clause, location, feedback)` · `Feedback` · `Job(kind, payload, status, result, error)`.

### Job (`jobs/registry.py`)
| `kind` | Việc | Xếp hàng bởi |
|---|---|---|
| `ingest_document` | Parse + chunk một tệp | `POST /corpus/upload` |
| `reindex` | Dựng chỉ mục từ kho công khai; gộp nếu đã có job đang chờ | `POST /index/reindex` |
| `eval_index` | Đánh giá chỉ mục bằng golden set, trả `would_promote` | `POST /index/{id}/evaluate` |
| `review_upload` | Ingest hồ sơ dự án rồi rà soát | `POST /reviews` |
| `review_document` | Rà soát tài liệu đã ingest | nội bộ |

### API (xem OpenAPI ở `/docs` khi chạy)
| Nhóm | Endpoint | Vai trò tối thiểu |
|---|---|---|
| Auth | `POST /auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` | công khai / có token |
| Quản trị | `POST/GET /admin/users`, `PATCH /admin/users/{id}` | admin |
| Kho | `POST /corpus/upload` (contributor), `GET /documents`, `GET /documents/{id}/chunks` | viewer đọc |
| Hiệu lực | `POST /validity/import` (contributor), `GET /validity/resolve`, `GET /validity/docs` | viewer đọc |
| Chỉ mục | `POST /index/reindex`, `POST /index/{id}/evaluate` (contributor), `GET /index/versions`, `POST /index/{id}/promote` | **promote: admin** |
| Hỏi đáp | `POST /qa/ask` | viewer |
| Tự đăng ký | `GET /auth/options`, `POST /auth/signup`, `POST /auth/google` | công khai |
| Mật khẩu | `POST /auth/password` | người đang đăng nhập |
| Đặt lại mật khẩu | `POST /admin/users/{id}/password` | admin |
| Trạng thái AI | `GET /ai/status` | viewer |
| Gói AI cá nhân | `GET/PUT /ai/personal`, `POST /ai/personal/test` | admin |
| Rà soát | `POST /reviews` (contributor), `GET /reviews`, `GET /reviews/{id}`, `GET /reviews/{id}/export?fmt=docx\|xlsx` | viewer đọc |
| Phản hồi | `POST /feedback` | viewer |
| Khác | `GET /jobs`, `GET /stats`, `GET /health` | viewer / công khai |

Vai trò: `viewer` < `contributor` < `admin`. Vai trò luôn lấy từ DB, không tin claim trong token.

---

## 4. Định dạng dữ liệu thành viên cung cấp

**Danh mục văn bản** (`data/samples/legal_docs.csv`): `key, doc_type, title, issuer, issued_date, effective_date, expired_date, status, source_url, aliases, note`.
**Quan hệ** (`legal_relations.csv`): `from_doc, relation, to_doc, effective_date, note` với `relation` ∈ `thay_the | sua_doi | bai_bo | huong_dan` (CSV dùng tên tiếng Việt; trong DB lưu `replaces | amends | repeals | guides`). Trạng thái văn bản: `in_force | partially_amended | expired | not_yet_effective | unknown`.

**Luật kiểm tra** (`data/samples/rules_sample.yaml`; đường dẫn qua `RULES_PATH`):
```yaml
rules:
  - id: lane-width-min-class3
    param: lane_width            # tên thông số mà LLM sẽ cố trích
    description: Bề rộng một làn xe
    op: ">="                     # >=, <=, >, <, ==, between
    threshold: 3.5               # hoặc [min, max] với between
    unit: m                      # chỉ nhận đơn vị trong UNITS của review/rules.py
    applies_if: { road_class: III }
    source_clause: "TCVN 4054:2005 Mục 5.2.3"
    quote: "Bề rộng một làn xe tối thiểu bằng 3.5 m đối với đường cấp III"
    severity: error              # error | warning
```
Luật phải do **người có chuyên môn đối chiếu với tiêu chuẩn gốc**. Tệp mẫu chỉ để minh hoạ.

**Golden set** (JSONL, mỗi dòng một ca): `{"question": "...", "expected": [{"doc_number": "TCVN 4054:2005", "label": "Mục 5.2.3"}], "at_date": "2024-01-01", "facts": ["..."]}`. Hiện chỉ đo `hit@k` và `mrr` của truy xuất; chưa có đo citation-precision hay recall lỗi rà soát. Đáp án khoá theo `(số hiệu, nhãn đoạn)` nên bền qua các lần re-index.

---

## 5. Chạy và kiểm thử

```bash
uv sync                                    # cài phụ thuộc (Python 3.12+)
export DATABASE_URL=sqlite:///./data/app.db ADMIN_PASSWORD='mat-khau-dai-it-nhat-10-ky-tu' \
       RULES_PATH=data/samples/rules_sample.yaml LLM_PROVIDER=fake EMBEDDER=fake
PYTHONPATH=backend uv run python -m app.auth.create_admin --username admin
PYTHONPATH=backend uv run uvicorn app.api.main:app --port 8000 &
PYTHONPATH=backend uv run python -m app.jobs.worker &
cd frontend && npm install && npm run dev  # http://localhost:5173 (proxy /api → :8000)

PYTHONPATH=backend uv run pytest -q        # ~180 test, không cần mạng
uv run ruff check backend
```

| Biến môi trường | Mặc định | Ý nghĩa |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./data/app.db` | Postgres dạng `postgresql+psycopg://...` |
| `ENV` | `dev` | `prod` bắt buộc `JWT_SECRET` ≥ 32 byte |
| `JWT_SECRET` | khoá dev | **Phải đổi ở prod** |
| `LLM_PROVIDER` | `fake` | `claude` cần `ANTHROPIC_API_KEY` |
| `LLM_MODEL_EXTRACT` / `LLM_MODEL_JUDGE` | `claude-haiku-5-5` / `claude-sonnet-5-5` | model rẻ để trích xuất, model mạnh để phán định |
| `PERSONAL_AI` | `0` | `1` cho phép quản trị viên dùng gói Claude/ChatGPT đã đăng nhập trên chính máy này; bị từ chối khi `ENV=prod` |
| `OPEN_SIGNUP` | `0` | `1` cho người ngoài tự đăng ký. Khi đó mỗi người chỉ thấy dự án và hồ sơ của mình, kho văn bản chỉ quản trị viên sửa |
| `GOOGLE_CLIENT_ID` | — | có thì trang đăng nhập hiện nút Google (chỉ khi `OPEN_SIGNUP=1`) |
| `AI_USER_MONTHLY_USD` / `AI_TOTAL_MONTHLY_USD` | `0.5` / `20` | hạn mức tiền AI ước tính mỗi tháng cho một người và cho cả hệ thống, khi `OPEN_SIGNUP=1` |
| `USER_STORAGE_MB` | `500` | dung lượng lưu tối đa của một người, khi `OPEN_SIGNUP=1` |
| `EMBEDDER` | `fake` | `bge-m3` (≈2,3 GB, cần `sentence-transformers`) |
| `RULES_PATH` | — | tệp luật YAML |
| `MAX_UPLOAD_MB` | 200 | trần upload |
| `DRAWING_DEM_PATH` | — | GeoTIFF độ cao cho tab Duyệt bản vẽ (mẫu: `samples/drawing/dem_demo.tif`) |
| `VITE_CESIUM_ION_TOKEN` | — | (frontend, tuỳ chọn) ảnh vệ tinh/địa hình Cesium ion; không có thì dùng bản đồ OSM |

### Duyệt bản vẽ
**Chạy nhanh trên máy cá nhân** (cần `uv` và Node 22). Lệnh tự cài thư viện ở lần đầu, in địa chỉ, tài khoản và mật khẩu thử:

```bash
bash bat-drawing.sh
```

**Xem nhanh nhất:** mở tab **Duyệt bản vẽ**, bấm **Mở mẫu** ở một trong hai dự án mẫu (cầu vượt gần Ngã Tư Sở, tuyến cao tốc có 8 lỗi). Mọi số liệu trong mẫu là giả định.

Với bản vẽ của bạn, đi theo thứ tự:
1. **Tạo dự án:** tên, khu vực (chọn sẵn hệ VN-2000), loại đường, tốc độ thiết kế.
2. **Đưa bản vẽ vào:** LandXML, DXF (lớp `TIM_TUYEN`, hoặc người dùng chọn nét trên lớp khác), IFC 4.3 có tim tuyến (`IfcAlignment`), bình đồ PDF vector, ảnh (dò tay) hoặc tự vẽ. Với PDF, hệ thống đọc nét, bạn đối chiếu, bấm hai điểm trên bản đồ và nhập trắc dọc.
3. **Kiểm tiêu chuẩn:** danh sách vi phạm theo lý trình; bấm một dòng thì bản đồ bay tới đoạn đó.
4. **Pháp lý:** tiêu chuẩn và văn bản ghi trong bản vẽ còn hiệu lực không.
5. **Phương án:** tìm cách giảm vi phạm, so trước và sau, áp dụng thành phiên bản mới hoặc quay lại.
6. **Đặt cầu** và **Giao cắt:** đặt cầu lên bản đồ, vẽ vật cản rồi kiểm giao nhau.
7. Trang **Giao thông:** ước tính độ trễ tại một nút trước và sau khi có cầu.
8. **Tải kết quả:** phiếu Excel, DXF, IFC, GLB.

Thử nhanh bằng `samples/drawing/tuyen_mau.xml` (8 lỗi gài sẵn) hoặc `samples/drawing/binh_do_mau_gia.pdf`.

**Kết quả chỉ để kiểm tra sơ bộ.** Ngưỡng trong `rules/cao_toc_v1.yaml` **chưa xác minh** (`verified_by: null`), chưa có bộ luật cho đường đô thị và cầu. Cái gì làm được và chưa được: [`docs/ke-hoach/TIEN_DO.md`](docs/ke-hoach/TIEN_DO.md). Bài kiểm trên trình duyệt: [`docs/drawing/e2e/README.md`](docs/drawing/e2e/README.md).

### Triển khai VPS
`bash trien-khai.sh` trên máy chủ đã cài Docker: hỏi tên miền và khoá, tự xin chứng chỉ HTTPS, mở đăng ký cho người ngoài. Chưa có tên miền thì nhấn Enter để nhận địa chỉ tạm. Sao lưu hằng ngày vào `sao-luu/`. Hướng dẫn: [`TRIEN_KHAI.md`](TRIEN_KHAI.md).

Muốn tự đặt sau một lớp TLS khác: `cp deploy/.env.example .env`, điền giá trị, rồi `docker compose up -d --build` (dịch vụ: `db` postgres, `api`, `worker`, `web` nginx). Tạo admin đầu tiên:
`docker compose exec -e ADMIN_PASSWORD=... api python -m app.auth.create_admin --username admin`.

CI dựng ảnh Docker thật và chạy thử cả cụm ở mỗi PR. **Chưa triển khai lên VPS thật lần nào.**
**TLS:** cổng web (80) chỉ phục vụ HTTP — bắt buộc đặt sau lớp TLS (Caddy/Cloudflare/nginx-ssl) trước khi người dùng thật đăng nhập; không mở cổng 80 trực tiếp ra Internet.

---

## 6. Quy ước làm việc

- Python 3.12, FastAPI, SQLAlchemy 2.x (`Mapped[...]`), pydantic v2. DB phải chạy được cả SQLite và Postgres chỉ bằng đổi `DATABASE_URL` (không dùng tính năng riêng một loại).
- Mã nguồn `backend/app/<module>/`, test `backend/tests/test_<module>_*.py`; `pythonpath = backend` nên import là `from app.core... import ...`.
- Thông báo cho người dùng bằng **tiếng Việt**; tên biến/hàm tiếng Anh.
- Mỗi lỗi bảo mật hoặc hành vi quan trọng sửa xong phải có **test hồi quy** (xem `test_security_regressions.py`, `test_auth_attacks.py`, `test_robustness.py` làm mẫu).
- Fixture dữ liệu mẫu trong test phải phản ánh cấu trúc thật: tài liệu tham chiếu thuộc dataset `legal_corpus` (dùng `corpus_version_id` trong `conftest.py`).
- Làm việc theo nhánh, mỗi việc một worktree; merge khi test và lint xanh.

### Công thức thêm tính năng thường gặp
- **Thêm job**: viết hàm `@job_handler("tên")` trong module, import module đó ở `jobs/handlers.py`, thêm route enqueue + test chạy bằng `run_once`.
- **Thêm LLM/embedding khác**: cài đặt `LLMProvider`/`Embedder`, đăng ký trong `get_provider`/`get_embedder`, **luôn có bản Fake**.
- **Thêm luật kiểm tra**: sửa YAML + thêm ca vào golden/hồ sơ mẫu có lỗi cài sẵn để đo recall.
- **Thêm loại văn bản**: thêm mẫu nhận diện trong `validity/refs.py` kèm test các biến thể cách viết.

---

## 7. Hiện trạng, giới hạn, hướng phát triển

**Đã có:** nạp và tách đoạn, đồ thị hiệu lực, truy xuất lai, hỏi đáp có verifier, pipeline rà soát, xuất Word/Excel, đánh giá champion/challenger, phản hồi, giao diện web đầy đủ, xác thực/phân quyền đã qua review bảo mật.

**Chưa đo được (cần dữ liệu thật):** hit@k/MRR trên tiêu chuẩn thật, recall lỗi trên hồ sơ thật, thời gian tiết kiệm. Hệ thống hiện kiểm thử với embedder giả và dữ liệu mẫu nhỏ; các con số "giảm 60–70% thời gian" trong ý tưởng ban đầu **chưa có căn cứ**.

**Giới hạn đã biết**
- PDF scan chỉ đánh dấu `needs_ocr`, chưa có OCR. Bảng phức tạp và công thức chưa xử lý riêng.
- Phán định định tính kiểm được *trích dẫn có thật*, chưa kiểm được *trích dẫn có chứng minh kết luận*; LLM trích sai thông số có thể làm sót cảnh báo — người rà soát vẫn cần xem.
- Tài liệu đánh dấu mật bị loại khỏi tìm kiếm (cần cơ chế riêng nếu muốn tìm nội bộ mà không gửi ra ngoài, ví dụ LLM chạy cục bộ).
- Bản quyền TCVN: chỉ nạp bản có nguồn hợp pháp; trường `source`/`license` bắt buộc.
- Chưa có họ refresh-token theo thiết bị; blob mồ côi sau upload hỏng chưa được dọn.

**Hướng tiếp theo:** nạp bộ tiêu chuẩn thật và viết golden set; fine-tune retriever/reranker từ phản hồi; OCR/LLM-vision cho bảng khó; chưng cất phán định đã duyệt thành classifier nhỏ để giảm chi phí API; LLM cục bộ cho hồ sơ mật.
