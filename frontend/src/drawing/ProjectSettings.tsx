import { useState } from "react";
import { roadClasses, streets, surfaces, type ProjectSettings, type Street, type Surface } from "./api";

export const newRoad: ProjectSettings = { design_speed_kmh: 100, road_class: "cao_toc", terrain: "dong_bang", surface: null, street: null };
export const settingsOf = ({ design_speed_kmh, road_class, terrain, surface, street }: ProjectSettings): ProjectSettings =>
  ({ design_speed_kmh, road_class, terrain, surface: surface ?? null, street: street ?? null });
const classOf = (key: string) => roadClasses[key as keyof typeof roadClasses];

/** Loại đường, tốc độ, địa hình và phần riêng của đường đô thị. Dùng chung cho lúc tạo và lúc sửa dự án. */
export function RoadFields({ value, onChange }: { value: ProjectSettings; onChange: (next: ProjectSettings) => void }) {
  const urban = value.road_class === "do_thi", speed = value.design_speed_kmh;
  const speeds = classOf(value.road_class)?.speeds ?? [];
  return <>
    <label>Loại đường
      <select data-testid="road-class" value={value.road_class} onChange={e => {
        const next = e.target.value;
        onChange({ ...value, road_class: next, design_speed_kmh: classOf(next).speeds[0], street: null, surface: null });
      }}>
        {!speeds.length && <option value={value.road_class}>{value.road_class}</option>}
        {Object.entries(roadClasses).map(([key, c]) => <option key={key} value={key}>{c.label}</option>)}
      </select>
    </label>
    <label>Tốc độ thiết kế
      <select value={speed} onChange={e => {
        const next = Number(e.target.value), { street } = value;
        onChange({ ...value, design_speed_kmh: next, street: street && streets[street].speeds.includes(next) ? street : null });
      }}>
        {!speeds.includes(speed) && <option value={speed}>{speed} km/h</option>}
        {speeds.map(n => <option key={n} value={n}>{n} km/h</option>)}
      </select>
    </label>
    <label>Địa hình
      <select value={value.terrain} onChange={e => onChange({ ...value, terrain: e.target.value })}>
        <option value="dong_bang">Đồng bằng</option><option value="doi">Đồi</option><option value="nui">Núi</option>
      </select>
    </label>
    {urban && <label>Cấp đường
      <select data-testid="street" value={value.street ?? ""} onChange={e => onChange({ ...value, street: e.target.value as Street || null })}>
        <option value="">Chưa rõ</option>
        {Object.entries(streets).filter(([key, s]) => s.speeds.includes(speed) || key === value.street).map(([key, s]) => <option key={key} value={key}>{s.label}</option>)}
      </select>
    </label>}
    {urban && <label>Loại mặt đường
      <select data-testid="surface" value={value.surface ?? ""} onChange={e => onChange({ ...value, surface: e.target.value as Surface || null })}>
        <option value="">Chưa rõ</option>
        {Object.entries(surfaces).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
      </select>
    </label>}
  </>;
}

export function RoadNote({ value }: { value: ProjectSettings }) {
  if (value.road_class !== "do_thi") return null;
  return <p className="msg info">Đường đô thị được kiểm theo QCVN 07-4:2023/BXD. Các ngưỡng này chưa có kỹ sư duyệt.
    Hệ thống chưa kiểm nút giao và hè phố.
    {!value.street && " Chưa chọn cấp đường thì không kiểm được số làn và dải phân cách. Nếu chỉ vẽ riêng cầu vượt, hãy để “Chưa rõ” vì cầu có thể ít làn hơn đường."}
    {!value.surface && " Chưa chọn loại mặt đường thì không kiểm được dốc ngang."}</p>;
}

const terrains: Record<string, string> = { dong_bang: "đồng bằng", doi: "đồi", nui: "núi" };

/** Sửa khai báo của dự án đã tạo. Bản vẽ, cầu và hồ sơ giữ nguyên. */
export function SettingsPanel({ value, checked, busy, onSave }: {
  value: ProjectSettings; checked: boolean; busy: boolean; onSave: (next: ProjectSettings) => Promise<void>;
}) {
  const [draft, setDraft] = useState(value);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const same = JSON.stringify(settingsOf(draft)) === JSON.stringify(settingsOf(value));
  async function save() {
    setSaving(true); setError("");
    try { await onSave(draft); }
    catch (e) { setError(e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ. Hãy thử lại."); }
    finally { setSaving(false); }
  }
  return <details className="card project-settings" data-testid="project-settings">
    <summary>Sửa thông tin đường: {[classOf(value.road_class)?.label ?? value.road_class, `${value.design_speed_kmh} km/h`, terrains[value.terrain] ?? value.terrain,
      value.street && streets[value.street].label, value.surface && surfaces[value.surface]].filter(Boolean).join(" · ")}</summary>
    <fieldset className="row" disabled={busy || saving}>
      <RoadFields value={draft} onChange={setDraft}/>
      <button type="button" className="p" data-testid="settings-save" disabled={same} onClick={() => void save()}>{checked ? "Lưu và kiểm tra lại" : "Lưu"}</button>
      <RoadNote value={draft}/>
      <p className="muted">Bản vẽ, tên và hệ tọa độ giữ nguyên.{checked && " Kết quả kiểm cũ được thay bằng kết quả mới."}</p>
    </fieldset>
    {error && <p className="msg bad" role="alert">{error}</p>}
  </details>;
}
