"""Chuẩn hóa lô hn01 từ tệp đã tải; không gọi mạng và không ghi đè."""

import argparse
import csv
import json
from contextlib import ExitStack
from math import ceil, floor
from pathlib import Path

import numpy as np
import rasterio
from app.drawing.archive import FIELDS, digest, verify
from app.site import LocalSiteProvider
from lxml import etree
from rasterio.merge import merge
from shapely import get_parts
from shapely.geometry import LineString, MultiLineString, MultiPolygon, Polygon, box, mapping
from shapely.ops import polygonize_full, unary_union

BBOX = (105.810, 20.994, 105.830, 21.012)
OSM_LICENSE = "ODbL 1.0 · © OpenStreetMap contributors · https://www.openstreetmap.org/copyright"
DEM_LICENSE = "Copernicus DEM GLO-30 Public · https://registry.opendata.aws/copernicus-dem/"
RAIL = {"rail", "subway", "light_rail", "tram", "monorail", "narrow_gauge"}
TAGS = {
    "name",
    "ref",
    "highway",
    "building",
    "building:levels",
    "height",
    "railway",
    "waterway",
    "bridge",
    "tunnel",
    "layer",
}


def _tags(element):
    return {t.get("k"): t.get("v") for t in element.findall("tag") if t.get("k") in TAGS}


def _clip(shape, polygon=False):
    keep = ("Polygon", "MultiPolygon") if polygon else ("LineString", "MultiLineString")
    clipped = shape.intersection(box(*BBOX))
    if clipped.is_empty:
        return None
    if clipped.geom_type in keep:
        return clipped
    members = [part for part in get_parts(clipped) if part.geom_type == keep[0] and not part.is_empty]
    if members:
        return (MultiPolygon if polygon else MultiLineString)(members)
    return None


def read_osm(path):
    document = etree.parse(
        str(path), etree.XMLParser(resolve_entities=False, load_dtd=False, no_network=True)
    )
    if document.docinfo.doctype or document.getroot().tag != "osm":
        raise ValueError("Cần XML OSM nguyên bản không có khai báo DTD")
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in document.findall("node")}
    ways = {
        way.get("id"): (way, [nodes.get(nd.get("ref")) for nd in way.findall("nd")])
        for way in document.findall("way")
    }
    layers = {k: [] for k in ("roads", "buildings", "rail", "waterways")}
    omitted = {"building_relations": 0, "invalid_building_ways": 0}
    covered = set()

    def add(layer, identifier, tags, geometry, polygon=False):
        if clipped := _clip(geometry, polygon):
            layers[layer].append(
                {
                    "type": "Feature",
                    "id": identifier,
                    "properties": {**tags, "osm_id": identifier},
                    "geometry": mapping(clipped),
                }
            )

    for relation in document.findall("relation"):
        tags = _tags(relation)
        if (
            tags.get("building") in (None, "no", "construction")
            or relation.find("tag[@k='type'][@v='multipolygon']") is None
        ):
            continue
        rings = {"outer": [], "inner": []}
        ids = []
        for member in relation.findall("member[@type='way']"):
            role = member.get("role") or "outer"
            if role not in rings:
                continue
            key = member.get("ref")
            pts = ways.get(key, (None, []))[1]
            if len(pts) < 2 or None in pts:
                break
            rings[role].append(LineString(pts))
            ids.append(key)
        else:
            outer, *outer_errors = polygonize_full(rings["outer"])
            inner, *inner_errors = polygonize_full(rings["inner"])
            if not outer.is_empty and all(error.is_empty for error in outer_errors + inner_errors):
                add(
                    "buildings",
                    f"relation/{relation.get('id')}",
                    tags,
                    unary_union(outer.geoms).difference(unary_union(inner.geoms)),
                    True,
                )
                covered.update(ids)
                continue
        omitted["building_relations"] += 1

    for key, (way, pts) in ways.items():
        if len(pts) < 2 or None in pts:
            continue
        tags = _tags(way)
        identifier = "way/" + key
        for layer, keep in (
            ("roads", tags.get("highway") not in (None, "construction", "proposed")),
            ("waterways", tags.get("waterway") in {"river", "canal", "stream", "drain", "ditch"}),
            ("rail", tags.get("railway") in RAIL),
        ):
            if keep:
                add(layer, identifier, tags, LineString(pts))
        if key not in covered and tags.get("building") not in (None, "no", "construction"):
            if len(pts) >= 4 and pts[0] == pts[-1] and (polygon := Polygon(pts)).is_valid:
                add("buildings", identifier, tags, polygon, True)
            else:
                omitted["invalid_building_ways"] += 1
    return layers, omitted


def read_sources(root):
    with (root / "sources.tsv").open(encoding="utf-8") as stream:
        rows = {name: (url, date) for name, url, date in csv.reader(stream, delimiter="\t")}
    if set(rows) != {"osm-hn01.xml", "glo30-N20.tif", "glo30-N21.tif"}:
        raise ValueError("Cần đủ một bản OSM và hai ô DEM, kèm ngày nhận")
    return rows


def write_json(path, data):
    with path.open("x", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        stream.write("\n")


def build(root):
    raw = root / "raw/hn01"
    out = root / "normalized/hn01"
    manifest = root / "site.json"
    if out.exists() or manifest.exists():
        raise FileExistsError("Đã có lô chuẩn hóa; dùng thư mục lô mới")
    sources = read_sources(root)
    layers, omitted = read_osm(raw / "osm-hn01.xml")
    if not all(layers.values()):
        raise ValueError("Có lớp OSM rỗng, cần đối chiếu trước khi bàn giao")
    out.mkdir(parents=True)
    assets, rows = {}, []

    def record(name, target, license_name, transform, records, *, source=None, received_at=None):
        origin = raw / name
        url, received = sources[name]
        rel = target.relative_to(root).as_posix()
        sha = digest(target)
        rows.append(
            [
                origin.relative_to(root).as_posix(),
                digest(origin),
                rel,
                sha,
                source or url,
                license_name,
                received_at or received,
                transform,
                records,
                "needs_review",
            ]
        )
        return {
            "path": rel,
            "sha256": sha,
            "source": source or url,
            "license": license_name,
            "received_at": received_at or received,
        }

    for kind, features in layers.items():
        path = out / f"{kind}.geojson"
        write_json(
            path,
            {
                "type": "FeatureCollection",
                "features": features,
                "attribution": "© OpenStreetMap contributors",
            },
        )
        assets[kind] = record(
            "osm-hn01.xml", path, OSM_LICENSE, f"OSM XML → {kind} GeoJSON; cắt bbox", len(features)
        )

    with rasterio.Env(GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR", GDAL_PAM_ENABLED="NO"), ExitStack() as stack:
        tiles = [
            stack.enter_context(rasterio.open(raw / name, driver="GTiff"))
            for name in ("glo30-N20.tif", "glo30-N21.tif")
        ]
        if any(tile.crs.to_epsg() != 4326 or tile.count != 1 for tile in tiles):
            raise ValueError("Ô GLO-30 không có cấu hình raster dự kiến")
        # Nới thêm một pixel quanh vùng yêu cầu; giữ lưới gốc, không nội suy độ cao.
        xres, yres = tiles[0].res
        w, s, e, n = BBOX
        left, bottom = tiles[0].bounds[:2]
        bounds = (
            left + (floor((w - left) / xres) - 1) * xres,
            bottom + (floor((s - bottom) / yres) - 1) * yres,
            left + (ceil((e - left) / xres) + 1) * xres,
            bottom + (ceil((n - bottom) / yres) + 1) * yres,
        )
        data, transform = merge(tiles, bounds=bounds, nodata=-9999, masked=True)
        if not np.isfinite(data.compressed()).all() or data.mask.any():
            raise ValueError("DSM mẫu có ô thiếu hoặc không hữu hạn")
        south = out / "dem-source-n20.json"
        write_json(
            south,
            {"source": sources["glo30-N20.tif"][0], "bbox": tuple(tiles[0].bounds), "role": "south_input"},
        )
        record("glo30-N20.tif", south, DEM_LICENSE, "Thống kê ô nguồn phía nam", 1)
        dem_path = out / "dem.tif"
        with rasterio.open(
            dem_path,
            "w",
            driver="GTiff",
            transform=transform,
            crs="EPSG:4326",
            width=data.shape[2],
            height=data.shape[1],
            count=1,
            dtype=data.dtype,
            nodata=-9999,
            compress="deflate",
        ) as dataset:
            dataset.write(data.filled(-9999))
    names = ("glo30-N20.tif", "glo30-N21.tif")
    dem = record(
        "glo30-N21.tif",
        dem_path,
        DEM_LICENSE,
        "Ghép hai ô N20/N21; cắt theo lưới gốc",
        1,
        source=" ; ".join(sources[name][0] for name in names),
        received_at=max(sources[name][1] for name in names),
    )
    with (out / "manifest.csv").open("x", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream)
        writer.writerow(FIELDS)
        writer.writerows(rows)
    write_json(
        manifest,
        {
            "schema_version": 1,
            "package_id": "hn01",
            "bbox": BBOX,
            "osm": assets,
            "dem": {**dem, "vertical_datum": "EGM2008", "unit": "m", "surface": "dsm"},
        },
    )
    provider = LocalSiteProvider(manifest)
    assert provider.sample_dem(105.82, 21.0035) is not None
    print(
        json.dumps(
            {
                "counts": {k: len(v) for k, v in layers.items()},
                "omitted": omitted,
                "archive_records": verify(root, "hn01"),
                "dem_resolution": provider.dem_info().resolution,
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Thư mục chứa raw/hn01 và sources.tsv")
    build(parser.parse_args().root.resolve())
