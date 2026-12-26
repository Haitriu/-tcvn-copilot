"""Phiếu để kỹ sư đối chiếu và duyệt trị số của bộ luật: `python -m app.drawing.review_sheet phieu.html`.

Phiếu chỉ in lại tệp luật. Chương trình không đọc phiếu và không ghi `verified_by`.
"""

import hashlib
import json
import sys
from html import escape
from pathlib import Path

import yaml

from app.drawing.models import STREETS, SURFACES
from app.drawing.rules import (
    PACKS,
    RULES_DIR,
    ClearancePreset,
    Rule,
    SightLimit,
    Threshold,
    load_clearances,
    load_rules,
    load_sight,
)

_TITLES = {"cao_toc": "Đường cao tốc", "do_thi": "Đường đô thị"}
_KEYS = {
    "radius_below": "khi R nhỏ hơn", "length_min": "dài tối thiểu", "same_direction": "cùng chiều",
    "opposite_direction": "ngược chiều", "max": "tối đa", "for_radius": "bắt buộc khi R nhỏ hơn",
    "min": "tối thiểu", "max_on_steep_grade": "dài tối đa khi dốc", "cut_max": "đào", "fill_max": "đắp",
    "from_lanes": "khi số làn từ",
    **{k: f"mặt {v}:" for k, v in SURFACES.items()}, **{k: f"{v}:" for k, v in STREETS.items()},
}
_STYLE = """@page{size:A4 landscape;margin:12mm}body{font:10pt/1.4 "DejaVu Sans",Arial,sans-serif;color:#111;margin:16px}
table{border-collapse:collapse;width:100%;margin:6px 0 16px}th,td{border:1px solid #777;padding:4px 6px;text-align:left;vertical-align:top}
th{background:#eee}tr{break-inside:avoid}h1{font-size:15pt}h2{font-size:12pt;break-after:avoid}code{font-size:8pt}.o{white-space:nowrap}
.k{display:flex;gap:30px;margin-top:24px}.k div{flex:1;border-top:1px solid #777;padding-top:4px}"""


def fingerprint(rule: Rule | ClearancePreset | SightLimit) -> str:
    """Mã của nội dung luật. Sửa trị số hay nguồn thì mã đổi, nên chữ ký trên phiếu cũ không dùng được cho luật mới."""
    content = rule.model_dump(exclude={"verified_by", "title", "label", "severity"})
    return hashlib.sha256(json.dumps(content, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def _text(value: Threshold) -> str:
    if value is None:
        return "không yêu cầu"
    if isinstance(value, dict):
        if value.keys() == {"min", "max"}:
            return f"từ {_text(value['min'])} đến {_text(value['max'])}"
        if "reduce" in value:
            cuts = "; ".join(f"R tới {radius} m giảm {_text(cut)}" for radius, cut in value["reduce"].items())
            return f"tối đa {_text(value['max'])}; {cuts}"
        return "; ".join(
            f"{_KEYS.get(k, k + '%:')} {_text(v)}" for k, v in value.items() if v != {}
        )
    return f"{value:g}".replace(".", ",")


def _numeric(value: Threshold) -> bool:
    return any(_numeric(v) for v in value.values()) if isinstance(value, dict) else value is not None


def _row(rule: Rule | ClearancePreset | SightLimit, title: str, values: str, source: str, checked: str) -> str:
    cells = [f"<b>{escape(rule.id)}</b><br><code>{fingerprint(rule)}</code>", escape(title), values, escape(source), escape(checked)]
    return "<tr>" + "".join(f"<td>{c}</td>" for c in cells) + '<td class="o">☐ Đúng<br>☐ Sai</td><td></td></tr>'


def build() -> str:
    checked = yaml.safe_load((RULES_DIR / "doi-chieu.yaml").read_text(encoding="utf-8"))
    head = "<table><thead><tr><th>Mã và dấu nội dung</th><th>Hệ thống báo khi</th><th style='width:22%'>Trị số đang dùng</th><th>Nguồn</th>" \
        "<th style='width:12%'>Duet đã dò</th><th>Kỹ sư</th><th style='width:16%'>Ghi chú</th></tr></thead><tbody>"
    parts = []
    for road_class, path in PACKS.items():
        rows = []
        for rule in load_rules(path, allow_unverified=True):
            if not any(_numeric(v) for v in rule.thresholds.values()):
                continue
            values = "<br>".join(
                f"{speed} km/h: " + ("bắt buộc có" if rule.check == "spiral_present" and v == 0 else escape(_text(v)))
                for speed, v in rule.thresholds.items()
            )
            source = "; ".join(filter(None, (rule.citation.doc, rule.citation.clause, rule.citation.table)))
            rows.append(_row(rule, f"{rule.title} ({rule.unit})", values, source, checked["luat"][rule.id]))
        parts.append(f"<h2>{_TITLES[road_class]} ({escape(path.name)})</h2>{head}{''.join(rows)}</tbody></table>")
    rows = [_row(c, c.label, escape(_text(c.value_m)) + " m", c.source, checked["luat"][c.id]) for c in load_clearances()]
    parts.append(f"<h2>Tĩnh không cầu vượt trong đô thị</h2>{head}{''.join(rows)}</tbody></table>")
    rows = []
    for s in load_sight():
        values = "<br>".join(f"{speed} km/h: {escape(_text(v))} m" for speed, v in s.stopping_m.items())
        if s.obstacle_max_m is not None:
            values += f"<br>Vật cản trong tầm nhìn cao tối đa {escape(_text(s.obstacle_max_m))} m"
        rows.append(_row(s, s.label, values, s.source, checked["luat"][s.id]))
    parts.append(f"<h2>Tầm nhìn dừng xe</h2>{head}{''.join(rows)}</tbody></table>")
    sources = "".join(
        f"<li>{escape(name)}: {escape(url or 'chưa có bản chính thức, kỹ sư cần tự dùng bản của mình')}</li>"
        for name, url in checked["nguon"].items()
    )
    return f"""<!doctype html><html lang="vi"><head><meta charset="utf-8"><title>Phiếu duyệt trị số bộ luật</title>
<style>{_STYLE}</style></head><body><h1>Phiếu đối chiếu và duyệt trị số bộ luật</h1>
<p>Người duyệt nên là kỹ sư cầu đường có chứng chỉ hành nghề thiết kế công trình giao thông còn hiệu lực. Với từng dòng: mở
văn bản gốc, so trị số, xem luật có áp dụng đúng phạm vi không, rồi đánh dấu. Cột "Duet đã dò" do phần mềm ghi, không thay
cho việc duyệt. Dòng nào đánh dấu "Sai" thì ghi trị số hoặc phạm vi đúng.</p>
<p>Văn bản gốc:</p><ul>{sources}</ul>{''.join(parts)}
<div class="k"><div>Họ tên</div><div>Số chứng chỉ, lĩnh vực, hạng</div><div>Ngày duyệt</div><div>Chữ ký</div></div>
</body></html>
"""


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(build(), encoding="utf-8")
