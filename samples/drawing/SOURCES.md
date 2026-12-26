# Nguồn dữ liệu nền vùng demo (Hà Nam, quanh 105.905 E, 20.60 N)

- `dem_demo.tif`: cắt từ Copernicus DEM GLO-30 ô `Copernicus_DSM_COG_10_N20_00_E105_00_DEM` (AWS Open Data, tải 15/12/2026), vùng 105.86–105.99 E, 20.55–20.66 N, EPSG:4326, cao độ ellipsoid/EGM2008 theo tài liệu Copernicus (DSM, gồm cả nhà cửa, cây). © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA. Ô đầy đủ lưu ở `data/drawing/dem/` (không theo git).
- `osm_waterways.geojson`, `osm_roads.geojson`, `osm_residential.geojson`: OpenStreetMap qua Overpass API, cùng vùng, 15/12/2026. © OpenStreetMap contributors, ODbL 1.0.
- DEM ~30 m chỉ đủ cảnh báo sơ bộ; G-CUTFILL luôn là `needs_review`.
- `binh_do_mau_gia.pdf`: bình đồ **mẫu giả** do `docs/drawing/e2e/make_pdf_sample.py` sinh ra để thử bộ đọc PDF và E2E. Không phải hồ sơ thiết kế thật, không dùng để đánh giá độ chính xác.
- `ban_quet_gia.jpg`: bình đồ **mẫu giả** ở trên, làm giả như bản quét (nghiêng, sáng lệch, có nhiễu) bằng `docs/drawing/e2e/make_scan_sample.py`, để thử dò nét. Không phải bản quét thật.
- `trac_doc_mau_gia.pdf`: trắc dọc **mẫu giả** do `docs/drawing/e2e/make_profile_sample.py` sinh ra, cùng chiều dài với bình đồ mẫu giả. Không phải hồ sơ thiết kế thật.
- `trac_doc_sai_so_gia.pdf`: như trên nhưng cố ý ghi sai một cao độ (14.55 thay cho 11.55), để thử việc sửa bảng cọc. **Mẫu giả**.
- `anh_nghieng_gia.jpg`: ảnh chụp nghiêng **giả lập** của `binh_do_mau_gia.pdf`, do `docs/drawing/e2e/make_photo_sample.py` sinh ra. Không phải ảnh thật.
- `bo_ho_so_mau_gia.pdf`: ba tệp mẫu giả mặt cắt, trắc dọc, bình đồ gộp lại bằng `docs/drawing/e2e/make_set_sample.py`.
- `mat_cat_mau_gia.pdf`: mặt cắt ngang **mẫu giả** do `docs/drawing/e2e/make_section_sample.py` sinh ra. Không phải hồ sơ thiết kế thật.
- `binh_do_lop_la.dxf`: tuyến mẫu với tim nằm trên lớp tên khác, do `docs/drawing/e2e/make_dxf_sample.py` sinh ra để thử việc chọn nét. **Mẫu giả**, không phải hồ sơ thiết kế thật.
- `tuyen_ifc_viet_tay.ifc`: tim tuyến IFC 4.3 **viết tay**, không sinh từ bộ xuất của dự án, để thử bộ đọc IFC. **Mẫu giả**, không phải hồ sơ thiết kế thật. Đơn vị mm, góc độ, trục X của tệp hướng Bắc, Km 1+000 tại đầu tuyến (594000; 2278900), EPSG:5897. Đáp án: thẳng 200 m; cung trái R300 góc 30° (157,080 m); thẳng 100 m; clothoid 60 m (A = √24000); cung phải R400 dài 80 m; clothoid 60 m; thẳng 150 m; cuối tuyến (593816,098; 2279670,899). Trắc dọc: cao độ đầu 12 m, +2 %, đỉnh PVI Km 1+350 cao 19 m với parabol 100 m, rồi −1 %.
- `binh_do_cuc_bo.dxf`: tuyến ngắn vẽ bằng milimét quanh gốc tọa độ, do `docs/drawing/e2e/make_dxf_sample.py` sinh ra để thử việc đặt bản vẽ lên bản đồ. **Mẫu giả**, không phải hồ sơ thiết kế thật.
