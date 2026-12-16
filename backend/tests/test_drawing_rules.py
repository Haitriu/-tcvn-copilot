from collections.abc import Iterator
from pathlib import Path

import pytest
import yaml
from app.drawing.rules import DEFAULT_RULES_PATH, RuleError, Threshold, load_rules

_EXPECTED_IDS = {
    "H-RMIN", "H-SPIRAL", "H-TANGENT", "H-SE", "V-GMAX", "V-GLEN", "V-RCREST", "V-RSAG",
    "X-LANE", "X-COUNT", "X-SHOULDER", "X-MEDIAN", "G-CRS", "G-CUTFILL", "G-ROW", "G-CROSS",
}


def _leaves(value: Threshold) -> Iterator[float | None]:
    if isinstance(value, dict):
        for child in value.values():
            yield from _leaves(child)
    else:
        yield value


def test_default_rule_file_has_every_code_cited_and_unverified() -> None:
    # Ngưỡng do Antigravity trích nguồn web (docs/drawing/research/thresholds-raw.md); người chưa dò bản gốc.
    rules = load_rules(allow_unverified=True)
    assert len(rules) == len(_EXPECTED_IDS)
    assert {rule.id for rule in rules} == _EXPECTED_IDS
    for rule in rules:
        assert set(rule.thresholds) == {"80", "100", "120"}
        assert rule.verified_by is None
        numeric = [leaf for value in rule.thresholds.values() for leaf in _leaves(value) if leaf is not None]
        if rule.id in {"G-CRS", "G-ROW", "G-CROSS"}:
            assert not numeric
        else:
            assert numeric and all(leaf > 0 for leaf in numeric)
            assert rule.citation.doc and rule.citation.clause


def test_unverified_rules_are_rejected_by_default() -> None:
    with pytest.raises(RuleError, match="Luật chưa xác minh") as error:
        load_rules()
    assert all(code in str(error.value) for code in _EXPECTED_IDS)


@pytest.mark.parametrize("verified_by", ["Người duyệt mẫu", "  "])
def test_rule_verification_requires_a_name(tmp_path: Path, verified_by: str) -> None:
    entry = yaml.safe_load(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))[0]
    entry["verified_by"] = verified_by
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump([entry]), encoding="utf-8")
    if verified_by.strip():
        assert load_rules(path)[0].verified_by == verified_by
    else:
        with pytest.raises(RuleError, match="H-RMIN"):
            load_rules(path)


@pytest.mark.parametrize("raw", ["[", "rules: []", "[]", "- id: H-RMIN"])
def test_invalid_rule_files_are_rejected(tmp_path: Path, raw: str) -> None:
    path = tmp_path / "rules.yaml"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(RuleError):
        load_rules(path, allow_unverified=True)


def test_duplicate_rule_ids_are_rejected(tmp_path: Path) -> None:
    entry = yaml.safe_load(DEFAULT_RULES_PATH.read_text(encoding="utf-8"))[0]
    path = tmp_path / "rules.yaml"
    path.write_text(yaml.safe_dump([entry, dict(entry)]), encoding="utf-8")
    with pytest.raises(RuleError, match="Trùng mã luật: H-RMIN"):
        load_rules(path, allow_unverified=True)
