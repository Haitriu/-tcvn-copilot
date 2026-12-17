"""Xuất JSON Schema của `InfraModel` vào `docs/drawing/contracts/`.

Chạy: `PYTHONPATH=backend uv run python -m app.infra.schema`
"""

import json
from pathlib import Path

from app.infra.models import InfraModel

SCHEMA_PATH = Path(__file__).resolve().parents[3] / "docs" / "drawing" / "contracts" / "infra_model.schema.json"


def render() -> str:
    return json.dumps(InfraModel.model_json_schema(), indent=2, ensure_ascii=False, sort_keys=True) + "\n"


if __name__ == "__main__":
    SCHEMA_PATH.write_text(render(), encoding="utf-8")
