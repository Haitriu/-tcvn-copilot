# CONTEXT — bàn giao toàn bộ ngữ cảnh (Claude Code, 15/12/2026)

File này gom mọi thứ phiên Claude CLI đã biết, để người/AI sau tiếp tục mà không cần lịch sử chat.
Không chứa token, mật khẩu hay bí mật nào.

---

## 1. Hai hệ thống liên quan

### 1a. Trio Orbit LIVE (bộ điều phối 3 AI)
- Thư mục: `/home/trieupdh/.local/share/trio-orbit/v12/` (mã: `trio-live/`, Node 22, `node:sqlite`, CommonJS).
- Mở: `./start-trio.sh` (mở trình duyệt kèm phiên), dừng: `./stop-trio.sh`, xem 3 AI realtime trong terminal: `./xem-truc-tiep.sh`.
- Server chỉ bind `127.0.0.1:4719`. Token đăng nhập nằm trong `trio-live/data/runtime-live.json` (quyền 0600), được giữ nguyên qua các lần khởi động lại.
- Luồng mỗi lần chạy (run): prepare → check (pytest trong bwrap) → Claude plan → Codex implement → check → Antigravity qa_design → runner qa_run → Antigravity qa_verdict → Claude review → gate → `awaiting_approval`. Duyệt cần `{version, seq, snapshot}` của task.
- Mỗi run làm việc trong worktree riêng: `trio-work/P_da69af3ae5984abf/<run_id>/tree` (copy trạng thái hiện tại của repo, kể cả file chưa commit).
- Dự án trong Trio: **Duyệt Đường Drawing**, id `P_da69af3ae5984abf`. Ngân sách: run 4.000.000 token, dự án 30.000.000 (đã dùng ≈12,9 triệu).
- Model: Claude `claude-sonnet-5-5`; Codex `gpt-6.2-sol` (effort medium); Antigravity mặc định Gemini 4 Hydrogen. Chọn model/effort theo từng AI ở tab Effort của giao diện (lưu trong `project.models`).
- Giới hạn mỗi run 20 phút: quá thì run bị `blocked` ("quá 20 phút").
- Nhật ký tiến độ cài đặt: `v12/SETUP-STATUS.md`. Yêu cầu bảo mật gốc: `v12/TRIO-SETUP.md`.

**Những thay đổi Claude đã làm cho Trio trong phiên này:**
- `src/evidence.js` (mới): diff gửi cho QA/review giữ nguyên file, xếp hạng (mã nguồn < config < test < docs < schema/lock), tối đa 38.000 byte, báo file bị lược.
- `src/orchestrator.js`: QA/review nhận diff + "git facts" (test gốc bị sửa/xóa, file bị lược); không còn test fail mà review không yêu cầu sửa → chặn với lời nhắc "Bấm Kiểm thử lại" thay vì gọi Codex; action `reverify` (chạy lại từ bước check, không gọi Codex).
- `src/runner.js`: pytest chạy với `--disable-warnings`.
- `src/server.js`: route `stop|pause|resume|direct|reverify`; `GET /api/models`; giữ token qua khởi động lại.
- `src/models.js` (mới): liệt kê model (Claude cố định; Codex từ `~/.codex/models_cache.json`; agy qua `agy models`).
- `src/adapters.js`: agy `--model <model>-<effort>` (model Orchestrator không có hậu tố).
- `src/schema.js`: risk chấp nhận `low|medium|high`.
- `public/`: chọn Model ở tab Effort; log hiển thị model; tự đăng nhập lại khi server khởi động lại (sessionStorage `trio.t`); nút "↻ Kiểm thử lại (không gọi Codex)".
- `scripts/watch.js` + `v12/xem-truc-tiep.sh`: xem realtime có màu theo từng AI.
- Kiểm tra: `node trio-live/scripts/check.js` → syntax/reference/backend/ui đều true, 41/41 test backend.

**Script trợ giúp (scratchpad, sẽ mất khi xóa CLI — đây là nội dung để dựng lại):**
```js
// live.js — client API của Trio
const fs = require('fs');
const r = JSON.parse(fs.readFileSync('/home/trieupdh/.local/share/trio-orbit/v12/trio-live/data/runtime-live.json'));
const base = 'http://127.0.0.1:' + r.port;
exports.call = async (path, body) => {
  if (!exports.auth) {
    const s = await fetch(base + '/api/session', { method: 'POST', headers: { 'content-type': 'application/json', origin: base }, body: JSON.stringify({ token: r.token }) });
    const j = await s.json(); if (!s.ok) throw Error(j.error);
    exports.auth = { cookie: s.headers.get('set-cookie').split(';')[0], 'x-csrf': j.csrf, origin: base, 'content-type': 'application/json' };
  }
  const res = await fetch(base + path, body === undefined ? { headers: exports.auth } : { method: 'POST', headers: exports.auth, body: JSON.stringify(body) });
  const data = await res.json(); if (!res.ok) throw Error(res.status + ' ' + data.error); return data;
};
// Bắt đầu run:  call('/api/projects/P_da69af3ae5984abf/runs', {goal, criteria, kind:'feature', mode:'team'})
// Trạng thái:   call('/api/projects/P_da69af3ae5984abf') → .runs.at(-1).state / .files
// Sự kiện:      call('/api/projects/P_da69af3ae5984abf/events?limit=1000')
// Gộp (merge.js): nếu run cuối awaiting_approval → POST /tasks/<id>/approve {version,seq,snapshot},
//   rồi chép từng file trong run.files từ worktree tree/ sang repo (status D thì xóa). Không commit.
```
Lưu ý: không đặt `package.json` có `"type":"module"` cạnh các script `.js` này (sẽ hỏng `require`).

### 1b. Repo người dùng: `/home/trieupdh/projects/tcvn-copilot`
FastAPI + pydantic v2 + SQLAlchemy, uv, `.venv` Python 3.13; frontend React/Vite. `AGENTS.md`: agent **không được commit**.
Kế hoạch gốc: `/home/trieupdh/Downloads/TCVN-Copilot Drawing — Kế hoạch sprint 5 giờ.md` → `docs/drawing/PLAN.md`.

## 2. Đã làm (chưa commit gì)
| Đợt | Run Trio | Nội dung |
|---|---|---|
| 1 | run_9b51425dc9394a0e | hợp đồng `models.py` (RoadModel/Violation), `router.py` /drawing, `rules.py`, `docs/drawing/contracts/*.schema.json`, task T01–T12, sửa `api/main.py`, `api/limits.py` |
| 2 | run_0126d2e4dea24b3e | `geometry/` (line/arc/clothoid/parabol), `parsers/landxml.py` (chống XXE), `samples/` sinh dữ liệu mẫu |
| 3 | run_801cb59b7ce2405b | `checks/` (run_checks), `pipeline.py`, `report.py` (Excel), endpoint process/violations/report.xlsx, 1 dòng trong `jobs/handlers.py` |
| 4 | run_7effeaaa84904a03 | `geo/` (pyproj VN-2000↔WGS84, rasterio DEM), `corridor/` (trimesh → corridor.glb, đào/đắp), `checks/geographic.py` (G-CUTFILL, G-CROSS, G-ROW, G-CRS), `core/config.py` thêm `drawing_dem_path` |
| 5 | run_d675103bb5e74ae5 (**blocked** quá 20 phút; Claude tự build+E2E rồi chép tay) | `frontend/src/drawing/` (DrawingPage, MapViewer Cesium/resium, ViolationPanel, api.ts, css), sửa `App.tsx`, `api.ts` (thêm `requestResponse`), `vite.config.ts` (vite-plugin-cesium), `.gitignore` (+/frontend/node_modules) |
| 6 | run_592018c4fbc0485a | `parsers/dxf.py` (bình đồ layer TIM_TUYEN), nối upload/process .dxf, `test_drawing_dxf.py` |

Khác:
- Phụ thuộc: `uv add ezdxf shapely pyproj trimesh rasterio pymupdf pyyaml` (pyproject.toml, uv.lock); `npm install cesium resium` + `-D vite-plugin-cesium` (package.json/lock).
- `rules/cao_toc_v1.yaml`: Claude điền ngưỡng từ nghiên cứu, mọi `verified_by: null`. Giá trị (120/100/80 km/h): H-RMIN 650/450/240; H-SPIRAL bắt buộc khi R < 5500/4000/2500, Lct ≥ 210/210/170; H-TANGENT cùng chiều 720/600/480, ngược chiều 240/200/160 (TCVN 5729); H-SE ≤ 8%; V-GMAX 4/5/6% (dốc lên); V-GLEN min 300/250/200; V-RCREST 12000/6000/3000; V-RSAG 4000/3000/2000; X-LANE 3,75/3,75/3,5; X-COUNT 2; X-SHOULDER 3,0/3,0/2,5; X-MEDIAN 0,75; G-CUTFILL cao đào/đắp tối đa 12 m.
- `docs/drawing/research/thresholds-raw.md`: Antigravity (Gemini 4 Neon High) tra ngưỡng, mã EPSG, khu demo; mục 1.1 liệt kê 6 MÂU THUẪN giữa QCVN 117:2024 / TCVN 5729:2012 / TCVN 4054:2005.
- Dữ liệu mẫu `samples/drawing/`: `tuyen_mau.xml` + `.dxf` (8 lỗi gài: H-RMIN R=180 Km0+800–890, H-SPIRAL, H-TANGENT 15 m 890–905, V-GMAX 8% 0–400, V-RCREST R=800 364–436, X-LANE 3,0 m 3000–3300, X-COUNT 1 làn 3300–3500, X-SHOULDER 1,0 m 3500–3800), `tuyen_sach.xml` (không lỗi), `expected_violations.json`, `dem_demo.tif` (Copernicus GLO-30 cắt 105.86–105.99E, 20.55–20.66N), `osm_{waterways,roads,residential}.geojson`, `SOURCES.md` (ghi công). DEM gốc 48 MB ở `data/drawing/dem/` (git-ignored).
- Khu demo: Cao tốc Cầu Giẽ–Ninh Bình, Hà Nam, VN-2000 EPSG:5897 (TM-3 kinh tuyến 105°).
- `README.md`: thêm mục "Duyệt bản vẽ" + biến `DRAWING_DEM_PATH`, `VITE_CESIUM_ION_TOKEN`.
- `docs/drawing/STATUS.md`: tiến độ + việc của người dùng. `docs/drawing/e2e/`: script Playwright + ảnh chụp.

## 3. Bằng chứng (15/12/2026)
- `cd backend && ../.venv/bin/python -m pytest -q` → **313 passed**.
- `cd frontend && npm run build` → đạt.
- E2E: backend `uvicorn app.api.main:app --port 8000` + `python -m app.jobs.worker` + `npx vite --port 5173`, CSDL tạm, admin tạo bằng `ADMIN_PASSWORD=... python -m app.auth.create_admin --username admin`.
  Lệnh: `E2E_FILE=tuyen_mau.xml|tuyen_mau.dxf E2E_PASSWORD=... E2E_OUT=/tmp/e2e PLAYWRIGHT=/home/trieupdh/.local/share/trio-orbit/v12/trio-live/node_modules/playwright node docs/drawing/e2e/e2e.cjs`
  → XML: 7/7 bước, 8 vi phạm khớp lỗi gài; DXF: 7/7, 3 vi phạm bình đồ; 0 lỗi console. Chromium cần cờ swiftshader (đã có trong script).
  Môi trường shell cần: `PYTHONPATH=<repo>/backend DATABASE_URL=sqlite:///<tmp>/app.db DATA_DIR=<tmp> DRAWING_DEM_PATH=<repo>/samples/drawing/dem_demo.tif`.

## 4. Việc còn lại
Của người dùng:
1. Xác minh ngưỡng trong `rules/cao_toc_v1.yaml` với bản gốc văn bản, điền `verified_by` (nguồn hiện là web thứ cấp).
2. Xem diff, tự commit (bản sao lưu pyproject/uv.lock/package*.json cũ đã nằm trong scratchpad — sẽ mất; dùng `git diff` để xem thay đổi).
3. Tuỳ chọn: token Cesium ion.
Kỹ thuật (tuỳ chọn):
- Ranh giới tỉnh cho G-CRS (Overpass trả 502; hiện dùng khung Việt Nam thô).
- T11 đọc PDF, T12 IFC (`docs/drawing/tasks/T11-pdf.md`, `T12-ifc.md`).
- DXF: chưa đọc trắc dọc/mặt cắt; clothoid dây cung nhận gần đúng.
- Run đợt 5 trên Trio vẫn ở trạng thái blocked (code đã chép vào repo và kiểm chứng; có thể Dừng run đó trong giao diện).
Việc cũ của Trio chưa đụng tới: duyệt task "sum" ở dự án "Kiểm chứng LIVE · sum", hội đồng bài học (chỉ ghi nhớ khi người dùng duyệt sau khi 3 AI phản biện), bằng chứng ghi nhớ hai lần chạy.

## 5. Quy tắc người dùng đặt ra (giữ nguyên)
- Không tự bật tính phí/mua gói/dùng quyền quản trị; không xin dán token vào chat; đăng nhập thì mở luồng chính thức để người dùng tự làm.
- Không tắt sandbox, không sửa chính sách bảo mật, không chạy script tải về chưa kiểm tra.
- Trio chỉ bind loopback, kiểm Host/Origin, CSRF cho thao tác ghi, không CORS mở, không endpoint chạy shell tùy ý; chặn lộ bí mật; không đọc .env riêng, cookie, SSH key.
- Không dùng dữ liệu production khi kiểm thử. Không tự merge/push/deploy/commit.
- Bài học chỉ lưu khi người dùng duyệt sau hội đồng 3 AI; không tự nâng trần ngân sách nếu chưa được giao quyền.
- Giao tiếp bằng tiếng Việt.
