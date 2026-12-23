# Kho kiến thức kỹ thuật (CCR-003, phần A và B)

Lưu bảng số liệu kỹ thuật kèm nguồn gốc để tra cứu. **Tham khảo kỹ thuật, không phải căn cứ pháp lý.**
Kho này không vào chỉ mục, không vào hỏi đáp, không được bộ luật đọc.

## `POST /knowledge/sources` (contributor, multipart)

| Trường | Bắt buộc | Ghi chú |
|---|---|---|
| `file` | có | CSV (UTF-8, phân cách `,` `;` hoặc tab) hoặc XLSX. Tối đa 50.000 dòng, 200 cột |
| `title`, `license` | có | |
| `origin` | có | Mã quốc gia hai chữ cái nơi có số liệu: `VN`, `DE` |
| `evidence` | có | `measured`, `simulated`, `study`, `guidance`. Người nạp khai, hệ thống không đoán |
| `url` hoặc `doi` | có một | `https://…` hoặc `10.xxxx/yyyy` |
| `authors`, `year`, `record_type` | | `record_type` ví dụ `pile_load`, `cpt` |
| `confidential` | | `true`: chỉ người nạp và quản trị viên thấy |
| `units` | | JSON `{"Tải": "kN"}`. Cột không khai có đơn vị `null` |
| `group_by` | | JSON `["Mã cọc"]`: các cột nhận ra cùng một phép thử. Mặc định so mọi cột |
| `sha256` | | Nếu gửi thì phải khớp với tệp |

Trả 201 kèm `total_rows`, `distinct_groups` và `warnings`. Lỗi: 422 (thiếu thông tin, tệp không đọc được),
409 (tệp cùng SHA-256 đã có), 413 (quá lớn). Khi lỗi không lưu gì.

## Cách đọc bảng

- Dòng có chữ đầu tiên là tên cột. Tên cột không được trùng. Với XLSX, mọi trang tính đều được đọc, mỗi trang có tiêu đề riêng.
- `row_no` là số dòng thấy khi mở tệp bằng bảng tính, đếm từ 1, tính cả tiêu đề và dòng trống. Dòng trống không thành bản ghi.
- Ô trống là `null`. Không đổi đơn vị, không nội suy, không chép giá trị cho ô gộp.
- CSV: `12` và `1.5` thành số. `007`, `1,5`, `1.50`, `1e3`, `NaN` giữ nguyên là chữ.
- XLSX: lấy giá trị đã lưu, không lấy định dạng hiển thị. Ngày ghi theo ISO 8601.
  Công thức chưa có giá trị lưu sẵn thành `null` kèm cảnh báo.

## `GET /knowledge/sources`, `GET /knowledge/records` (viewer)

`records` lọc theo `record_type`, `origin`, `evidence`, `source_id`; phân trang bằng `limit` (tối đa 500) và `offset`.

- `total_rows` là số dòng, `distinct_groups` là số nhóm khác nhau. Số dòng không phải số thí nghiệm.
- `by_evidence` tách hai số trên theo loại bằng chứng. `mixed_evidence: true` khi có cả số đo và số mô phỏng.

Ví dụ một mục (số liệu bịa, chỉ để minh họa):

```json
{"source_title": "Bảng thử giả", "origin": "DE", "evidence": "measured", "license": "CC-BY-4.0",
 "label": "Tham khảo kỹ thuật, không phải căn cứ pháp lý", "file_sha256": "…",
 "sheet": "Cọc", "page": null, "row_no": 4, "record_type": "pile_load",
 "values": {"Mã cọc": "007", "Tải": 12.5, "Lún": null}, "units": {"Mã cọc": null, "Tải": "kN", "Lún": "mm"}}
```
