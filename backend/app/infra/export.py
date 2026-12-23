"""Xuất mô hình cầu ra STL, 3MF (in 3D mô hình thu nhỏ) và STEP AP214 (mở trong phần mềm CAD cơ khí).

STL và 3MF tính bằng milimét theo tỉ lệ thu nhỏ. STEP giữ kích thước thật, đơn vị mét. Trong STEP, các tam giác đồng
phẳng kề nhau được gộp thành một mặt để dễ đo và chọn; mặt cong (dầm trên đường cong, cọc) vẫn là nhiều mặt phẳng nhỏ.
"""

import io
import zipfile
from collections import defaultdict
from xml.sax.saxutils import quoteattr

import numpy as np
import trimesh
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components

from app.infra.bridge import BridgePiece
from app.infra.ifc import TIMESTAMP, step_real, step_string
from app.infra.studio import label

STL, THREEMF, STEP = "model/stl", "model/3mf", "model/step"


MAX_STEP_FACES = 60_000  # khoảng 40 MB


def _scaled(pieces: list[BridgePiece], scale: float) -> list[tuple[str, trimesh.Trimesh]]:
    """Thu nhỏ, đổi sang mm và đặt đáy mô hình ở độ cao 0."""
    low = np.min([p.mesh.bounds[0] for p in pieces], axis=0)
    result = []
    for piece in pieces:
        mesh = piece.mesh.copy()
        mesh.vertices = (mesh.vertices - low) * 1000 / scale
        result.append((label(piece), mesh))
    return result


def to_stl(pieces: list[BridgePiece], scale: float) -> bytes:
    return trimesh.util.concatenate([m for _, m in _scaled(pieces, scale)]).export(file_type="stl")


def to_3mf(pieces: list[BridgePiece], scale: float) -> bytes:
    """Mỗi bộ phận là một vật thể có tên, để tách hoặc ẩn trong phần mềm in."""
    objects, items = [], []
    for i, (name, mesh) in enumerate(_scaled(pieces, scale), 1):
        vertices = "".join(f'<vertex x="{x:.5f}" y="{y:.5f}" z="{z:.5f}"/>' for x, y, z in mesh.vertices)
        faces = "".join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in mesh.faces)
        objects.append(f'<object id="{i}" name={quoteattr(name)} type="model"><mesh><vertices>{vertices}</vertices>'
                       f"<triangles>{faces}</triangles></mesh></object>")
        items.append(f'<item objectid="{i}"/>')
    model = ('<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="vi" '
             'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             f"<resources>{''.join(objects)}</resources><build>{''.join(items)}</build></model>")
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in (
            ("[Content_Types].xml", ('<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
             '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
             '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')),
            ("_rels/.rels", ('<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
             '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')),
            ("3D/3dmodel.model", model),
        ):
            z.writestr(zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0)), text, zipfile.ZIP_DEFLATED)
    return stream.getvalue()


def _faces(mesh: trimesh.Trimesh) -> list[tuple[np.ndarray, list[list[int]]]]:
    """Các mặt phẳng tối đa: pháp tuyến và các vòng đỉnh, vòng ngoài đứng đầu."""
    normals, corners = mesh.face_normals, mesh.vertices
    pairs, edges = mesh.face_adjacency, mesh.face_adjacency_edges
    a, b = pairs[:, 0], pairs[:, 1]
    apex = mesh.faces[b].sum(axis=1) - edges.sum(axis=1)  # đỉnh của tam giác thứ hai không nằm trên cạnh chung
    off = np.abs(np.einsum("ij,ij->i", corners[apex] - corners[edges[:, 0]], normals[a]))
    flat = (np.einsum("ij,ij->i", normals[a], normals[b]) > 1 - 1e-10) & (off < 1e-7)
    n = len(mesh.faces)
    _, group = connected_components(coo_matrix((np.ones(flat.sum()), (a[flat], b[flat])), shape=(n, n)), directed=False)
    members = defaultdict(list)
    for face, g in enumerate(group):
        members[g].append(face)
    result = []
    for faces in members.values():
        directed = {(int(t[i]), int(t[(i + 1) % 3])) for t in mesh.faces[faces] for i in range(3)}
        border = {p: q for p, q in directed if (q, p) not in directed}
        if len(border) != sum((q, p) not in directed for p, q in directed):  # hai vòng chạm nhau tại một đỉnh
            result += [(normals[f], [[int(v) for v in mesh.faces[f]]]) for f in faces]
            continue
        loops = []
        while border:
            start, at = border.popitem()
            loop = [start]
            while at != start:
                loop.append(at)
                at = border.pop(at)
            loops.append(loop)
        normal = normals[faces[0]]

        def size(loop: list[int], normal: np.ndarray = normal) -> float:
            p = corners[loop]
            return float(np.dot(np.cross(p, np.roll(p, -1, axis=0)).sum(axis=0), normal))

        result.append((normal, sorted(loops, key=size, reverse=True)))
    return result


class _Step:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(self, text: str) -> str:
        self.lines.append(f"#{len(self.lines) + 1}={text};")
        return f"#{len(self.lines)}"

    def triple(self, kind: str, values: np.ndarray) -> str:
        return self.add(f"{kind}('',({','.join(step_real(float(v)) for v in values)}))")


def to_step(pieces: list[BridgePiece], name: str) -> bytes:
    w = _Step()
    context = w.add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")
    w.add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,{context})")
    product = w.add(f"PRODUCT({step_string(name)},{step_string(name)},'',({w.add(f"PRODUCT_CONTEXT('',{context},'mechanical')")}))")
    w.add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,({product}))")
    formation = w.add(f"PRODUCT_DEFINITION_FORMATION('','',{product})")
    view = w.add(f"PRODUCT_DEFINITION_CONTEXT('part definition',{context},'design')")
    shape = w.add(f"PRODUCT_DEFINITION_SHAPE('','',{w.add(f"PRODUCT_DEFINITION('design','',{formation},{view})")})")
    metre = w.add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT($,.METRE.))")
    radian = w.add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")
    solid_angle = w.add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")
    accuracy = w.add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-06),{metre},'distance_accuracy_value','')")
    space = w.add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(({accuracy}))"
                  f"GLOBAL_UNIT_ASSIGNED_CONTEXT(({metre},{radian},{solid_angle}))REPRESENTATION_CONTEXT('',''))")
    zero = w.triple("CARTESIAN_POINT", np.zeros(3))
    frame = w.add(f"AXIS2_PLACEMENT_3D('',{zero},{w.triple('DIRECTION', np.array((0, 0, 1)))},{w.triple('DIRECTION', np.array((1, 0, 0)))})")
    solids = []
    for piece in pieces:
        mesh = piece.mesh
        _, part_of = connected_components(coo_matrix(
            (np.ones(len(mesh.face_adjacency)), mesh.face_adjacency.T), shape=(len(mesh.faces),) * 2), directed=False)
        for number in range(part_of.max() + 1):
            body = mesh.submesh([np.flatnonzero(part_of == number)], append=True, repair=False)
            solids.append(_solid(w, body, label(piece) + (f" ({number + 1})" if part_of.max() else "")))
    brep = w.add(f"ADVANCED_BREP_SHAPE_REPRESENTATION({step_string(name)},({','.join([frame, *solids])}),{space})")
    w.add(f"SHAPE_DEFINITION_REPRESENTATION({shape},{brep})")
    head = ("ISO-10303-21;\nHEADER;\nFILE_DESCRIPTION(('So bo, can ky su kiem tra'),'2;1');\n"
            f"FILE_NAME('cau.step','{TIMESTAMP}',(''),(''),'','tcvn-copilot','');\n"
            "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));\nENDSEC;\nDATA;\n")
    return (head + "\n".join(w.lines) + "\nENDSEC;\nEND-ISO-10303-21;\n").encode("ascii")


def _solid(w: _Step, mesh: trimesh.Trimesh, name: str) -> str:
    points = mesh.vertices
    at: dict[int, str] = {}
    vertex: dict[int, str] = {}
    curve: dict[tuple[int, int], str] = {}

    def corner(i: int) -> str:
        if i not in vertex:
            at[i] = w.triple("CARTESIAN_POINT", points[i])
            vertex[i] = w.add(f"VERTEX_POINT('',{at[i]})")
        return vertex[i]

    def edge(a: int, b: int) -> str:
        low, high = min(a, b), max(a, b)
        if (low, high) not in curve:
            first, second = corner(low), corner(high)
            span = points[high] - points[low]
            length = float(np.linalg.norm(span))
            vector = w.add(f"VECTOR('',{w.triple('DIRECTION', span / length)},{step_real(length)})")
            curve[low, high] = w.add(f"EDGE_CURVE('',{first},{second},{w.add(f"LINE('',{at[low]},{vector})")},.T.)")
        return w.add(f"ORIENTED_EDGE('',*,*,{curve[low, high]},{'.T.' if a < b else '.F.'})")

    faces = []
    for normal, loops in _faces(mesh):
        bounds = []
        for k, loop in enumerate(loops):
            ring = w.add(f"EDGE_LOOP('',({','.join(edge(a, b) for a, b in zip(loop, loop[1:] + loop[:1], strict=True))}))")
            bounds.append(w.add(f"{'FACE_BOUND' if k else 'FACE_OUTER_BOUND'}('',{ring},.T.)"))
        along = points[loops[0][1]] - points[loops[0][0]]
        along = along - np.dot(along, normal) * normal
        axis = w.add(f"AXIS2_PLACEMENT_3D('',{at[loops[0][0]]},{w.triple('DIRECTION', normal)},"
                     f"{w.triple('DIRECTION', along / np.linalg.norm(along))})")
        faces.append(w.add(f"ADVANCED_FACE('',({','.join(bounds)}),{w.add(f"PLANE('',{axis})")},.T.)"))
    shell = w.add(f"CLOSED_SHELL('',({','.join(faces)}))")
    return w.add(f"MANIFOLD_SOLID_BREP({step_string(name)},{shell})")
