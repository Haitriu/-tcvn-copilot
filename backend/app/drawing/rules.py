from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, FiniteFloat, ValidationError

from app.drawing.models import Severity

DEFAULT_RULES_PATH = Path(__file__).resolve().parents[3] / "rules" / "cao_toc_v1.yaml"

type Threshold = FiniteFloat | None | dict[str, Threshold]


class RuleError(ValueError):
    """Tệp luật không hợp lệ hoặc chứa luật chưa được xác minh."""


class RuleCitation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    doc: str | None
    clause: str | None
    table: str | None


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    id: str
    title: str
    applies_to: dict[str, str]
    check: str
    thresholds: dict[str, Threshold]
    unit: str | None
    severity: Severity
    citation: RuleCitation
    verified_by: str | None


def load_rules(path: str | Path = DEFAULT_RULES_PATH, *, allow_unverified: bool = False) -> list[Rule]:
    """Đọc tệp YAML và chỉ chấp nhận luật chưa xác minh khi được cho phép."""
    try:
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError) as exc:
        raise RuleError(f"Không đọc được tệp luật: {path}") from exc

    if not isinstance(raw, list) or not raw:
        raise RuleError("Tệp luật phải chứa danh sách luật có ít nhất một mục.")

    rules: list[Rule] = []
    seen: set[str] = set()
    for index, entry in enumerate(raw, start=1):
        try:
            rule = Rule.model_validate(entry)
        except ValidationError as exc:
            fields = ", ".join(".".join(map(str, error["loc"])) or "mục luật" for error in exc.errors())
            raise RuleError(f"Luật ở mục {index} không hợp lệ: {fields}") from exc
        if rule.id in seen:
            raise RuleError(f"Trùng mã luật: {rule.id}")
        seen.add(rule.id)
        rules.append(rule)

    if not allow_unverified:
        unverified = [rule.id for rule in rules if not rule.verified_by]
        if unverified:
            raise RuleError(f"Luật chưa xác minh: {', '.join(unverified)}")
    return rules
