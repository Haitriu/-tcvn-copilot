"""Đọc bộ PlainXML kiểu mẫu G4-01 (nod/edg/con) thành khung mạng JSON cho /traffic/estimate.

Chỉ lấy hình học và hướng nối: độ dài cạnh tính từ tọa độ nút, tốc độ từ thuộc tính `speed`. Năng lực đoạn,
dòng bão hòa và pha đèn KHÔNG có trong PlainXML mẫu nên người dùng phải bổ sung. Nhiều kết nối làn giữa cùng một
cặp cạnh được gộp thành một hướng rẽ (nhóm làn). Chỉ dùng cho tệp cục bộ đã biết nguồn.
"""

from math import hypot
from pathlib import Path
from typing import Any
from xml.etree import ElementTree


def _items(path: Path, root_tag: str, item: str) -> list[dict[str, str]]:
    root = ElementTree.parse(path).getroot()
    if root.tag != root_tag or any(child.tag != item for child in root):
        raise ValueError(f"{path.name}: cấu trúc PlainXML không đúng ({root_tag}/{item})")
    return [dict(child.attrib) for child in root]


def network_skeleton(folder: Path, prefix: str, revision: str) -> dict[str, Any]:
    nodes = _items(folder / f"{prefix}.nod.xml", "nodes", "node")
    edges = _items(folder / f"{prefix}.edg.xml", "edges", "edge")
    connections = _items(folder / f"{prefix}.con.xml", "connections", "connection")
    xy = {n["id"]: (float(n["x"]), float(n["y"])) for n in nodes}
    seen: list[tuple[str, str]] = []
    for c in connections:
        if (c["from"], c["to"]) not in seen:
            seen.append((c["from"], c["to"]))
    return {
        "revision": revision,
        "nodes": [{"id": n["id"], "x": xy[n["id"]][0], "y": xy[n["id"]][1]} for n in nodes],
        "edges": [
            {
                "id": e["id"], "from": e["from"], "to": e["to"], "num_lanes": int(e["numLanes"]),
                "length_m": hypot(xy[e["to"]][0] - xy[e["from"]][0], xy[e["to"]][1] - xy[e["from"]][1]),
                "free_flow_speed_mps": float(e["speed"]),
            }
            for e in edges
        ],
        "connections": [{"from": a, "to": b} for a, b in seen],
    }
