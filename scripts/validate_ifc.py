"""Kiểm tệp IFC do dự án xuất bằng bộ kiểm lược đồ độc lập (IfcOpenShell), gồm cả quy tắc EXPRESS.

IfcOpenShell (LGPL) chỉ được cài tạm khi chạy lệnh này, không phải phụ thuộc của dự án:

    PYTHONPATH=backend uv run --with ifcopenshell==0.9.0.post1 --with lark python scripts/validate_ifc.py

Đạt nghĩa là tệp đúng lược đồ IFC4X3_ADD2. Không có nghĩa thiết kế đạt tiêu chuẩn.
"""

import json
import sys
import tempfile
from pathlib import Path

import ifcopenshell
import ifcopenshell.validate

from app.drawing.parsers.landxml import parse_landxml
from app.infra import infra_from_road
from app.infra.ifc import build_ifc
from app.infra.models import InfraModel

SAMPLES = Path(__file__).resolve().parents[1] / "samples" / "drawing"


def samples() -> dict[str, InfraModel]:
    def load(name: str) -> InfraModel:
        data = json.loads((SAMPLES / name).read_text(encoding="utf-8"))
        return InfraModel.model_validate(data.get("infra", data))

    return {
        "cau_mau": load("cau_mau_s204.json"),
        "nga_tu_so": load("s2-05-ngatu-so/bridge.infra.json"),
        "tuyen_mau": infra_from_road(parse_landxml(SAMPLES / "tuyen_mau.xml", crs="EPSG:5897")),
    }


def problems(data: bytes, path: Path) -> list[str]:
    path.write_bytes(data)
    written = sum(line.startswith(b"#") for line in data.splitlines())
    model = ifcopenshell.open(str(path))
    found = []
    # Bộ đọc bỏ qua thực thể lạ mà không báo lỗi, nên phải so số thực thể.
    if len(list(model)) != written:
        found.append(f"đọc được {len(list(model))}/{written} thực thể")
    log = ifcopenshell.validate.json_logger()
    ifcopenshell.validate.validate(model, log, express_rules=True)
    found.extend(f"{s.get('attribute')}: {str(s.get('message'))[:300]}" for s in log.statements)
    return found


def main() -> int:
    failed = False
    with tempfile.TemporaryDirectory() as folder:
        for name, infra in samples().items():
            found = problems(build_ifc(infra, ground=0.0, project_key=name).data, Path(folder) / f"{name}.ifc")
            print(f"{name}: {'đạt lược đồ' if not found else f'{len(found)} lỗi'}")
            for item in found:
                print("  -", " ".join(item.split()))
            failed |= bool(found)
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
