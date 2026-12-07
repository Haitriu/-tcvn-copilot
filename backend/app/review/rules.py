"""Rule DSL (YAML) so ngưỡng xác định — nguồn duy nhất của các ngưỡng số; người duyệt, có điều khoản nguồn."""

import operator
from dataclasses import dataclass

import yaml

UNITS: dict[str, tuple[str, float]] = {  # đơn vị → (đại lượng, hệ số về đơn vị chuẩn)
    "mm": ("length", 0.001), "cm": ("length", 0.01), "m": ("length", 1.0), "km": ("length", 1000.0),
    "pa": ("pressure", 1.0), "kpa": ("pressure", 1e3), "mpa": ("pressure", 1e6),
    "%": ("ratio", 1.0), "": ("none", 1.0), "km/h": ("speed", 1.0),
}
_OPS = {">=": operator.ge, "<=": operator.le, ">": operator.gt, "<": operator.lt, "==": operator.eq}


class RuleError(ValueError):
    pass


@dataclass(frozen=True)
class Rule:
    id: str
    param: str
    op: str
    threshold: float | tuple[float, float]
    unit: str
    source_clause: str
    quote: str = ""
    description: str = ""
    applies_if: dict[str, str] | None = None
    severity: str = "error"


@dataclass(frozen=True)
class ParamValue:
    param: str
    value: float | str
    unit: str = ""
    location: str = ""


def load_rules(text: str) -> list[Rule]:
    data = yaml.safe_load(text) or {}
    rules, seen = [], set()
    for raw in data.get("rules", []):
        try:
            op, threshold = raw["op"], raw["threshold"]
            if op == "between":
                threshold = (float(threshold[0]), float(threshold[1]))
            elif op in _OPS:
                threshold = float(threshold)
            else:
                raise RuleError(f"Toán tử không hỗ trợ: {op}")
            unit = str(raw.get("unit", "")).lower()
            if unit not in UNITS:
                raise RuleError(f"Đơn vị không hỗ trợ: {unit}")
            rule = Rule(raw["id"], raw["param"], op, threshold, unit, raw["source_clause"], raw.get("quote", ""),
                        raw.get("description", ""), {k: str(v) for k, v in (raw.get("applies_if") or {}).items()} or None,
                        raw.get("severity", "error"))
        except KeyError as exc:
            raise RuleError(f"Luật thiếu trường {exc}") from None
        if rule.id in seen:
            raise RuleError(f"Trùng id luật: {rule.id}")
        seen.add(rule.id)
        rules.append(rule)
    return rules


def convert(value: float, from_unit: str, to_unit: str) -> float | None:
    a, b = UNITS.get(from_unit.lower()), UNITS.get(to_unit.lower())
    if a is None or b is None or a[0] != b[0]:
        return None
    return value * a[1] / b[1]


@dataclass(frozen=True)
class RuleResult:
    rule: Rule
    status: str  # pass | fail | skipped | unit_mismatch
    param: ParamValue | None = None
    converted: float | None = None


def _applies(rule: Rule, params: list[ParamValue]) -> bool:
    if not rule.applies_if:
        return True
    have = {p.param: str(p.value).strip().casefold() for p in params}
    return all(have.get(k) == v.strip().casefold() for k, v in rule.applies_if.items())


def evaluate(rules: list[Rule], params: list[ParamValue]) -> list[RuleResult]:
    results: list[RuleResult] = []
    for rule in rules:
        if not _applies(rule, params):
            continue
        for p in (p for p in params if p.param == rule.param and not isinstance(p.value, str)):
            value = convert(float(p.value), p.unit, rule.unit)
            if value is None:
                results.append(RuleResult(rule, "unit_mismatch", p))
                continue
            if rule.op == "between":
                ok = rule.threshold[0] <= value <= rule.threshold[1]
            else:
                ok = _OPS[rule.op](value, rule.threshold)
            results.append(RuleResult(rule, "pass" if ok else "fail", p, value))
    return results
