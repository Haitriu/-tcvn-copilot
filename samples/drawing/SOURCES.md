# Nguồn dữ liệu nền vùng demo (Hà Nam, quanh 105.905 E, 20.60 N)

- `dem_demo.tif`: cắt từ Copernicus DEM GLO-30 ô `Copernicus_DSM_COG_10_N20_00_E105_00_DEM` (AWS Open Data, tải 15/12/2026), vùng 105.86–105.99 E, 20.55–20.66 N, EPSG:4326, cao độ ellipsoid/EGM2008 theo tài liệu Copernicus (DSM, gồm cả nhà cửa, cây). © DLR e.V. 2010–2014 and © Airbus Defence and Space GmbH 2014–2018 provided under COPERNICUS by the European Union and ESA. Ô đầy đủ lưu ở `data/drawing/dem/` (không theo git).
- `osm_waterways.geojson`, `osm_roads.geojson`, `osm_residential.geojson`: OpenStreetMap qua Overpass API, cùng vùng, 15/12/2026. © OpenStreetMap contributors, ODbL 1.0.
- DEM ~30 m chỉ đủ cảnh báo sơ bộ; G-CUTFILL luôn là `needs_review`.
