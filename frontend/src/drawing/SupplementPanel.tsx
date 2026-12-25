import { useEffect, useState } from "react";
import { postJson, request } from "../api";
import { parseProfile, profileError, ProfileTable, type ProfileRow } from "./ProfileTable";

type Section = { lanes: number; lane_width: number; shoulder_width: number; median_width: number; crown_pct: number };
type Profile = { z_start: number; z_end: number; points: { sta: number; elev: number; curve_length: number | null }[] };
type State = {
  revision: string; missing: ("section" | "profile")[]; length_m: number;
  current: { section: Section | null; profile: Profile | null } | null;
};

const sectionFields = [
  ["lanes", "Số làn mỗi chiều", "1"], ["lane_width", "Bề rộng làn (m)", "0.01"],
  ["shoulder_width", "Lề mỗi bên (m), trống nếu không rõ", "0.01"],
  ["median_width", "Dải phân cách (m), trống nếu không rõ", "0.01"],
  ["crown_pct", "Dốc ngang ra hai mép (%)", "0.1"],
] as const;
type SectionDraft = Record<(typeof sectionFields)[number][0], string>;
const emptySection: SectionDraft = { lanes: "", lane_width: "", shoulder_width: "", median_width: "", crown_pct: "" };
const text = (v: number | null | undefined) => v ? String(v) : "";
const message = (e: unknown) => e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ.";

/** Bản vẽ không ghi mặt cắt hoặc trắc dọc: người dùng khai để dựng được 3D. Tệp gốc giữ nguyên. */
export function SupplementPanel({ id, version, busy, onSaved }: {
  id: string; version: unknown; busy: boolean; onSaved: () => void;
}) {
  const [state, setState] = useState<State>();
  const [section, setSection] = useState(emptySection);
  const [ends, setEnds] = useState({ z_start: "", z_end: "" });
  const [rows, setRows] = useState<ProfileRow[]>([]);
  const [confirmed, setConfirmed] = useState(false);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    setConfirmed(false); setError("");
    // Dự án mẫu cũ không có bản vẽ gốc thì không có gì để khai thêm.
    request<State>(`/drawing/projects/${id}/supplement`, { signal: controller.signal }).then(next => {
      if (controller.signal.aborted) return;
      setState(next);
      const { section: s, profile: p } = next.current ?? {};
      setSection(s ? { lanes: String(s.lanes), lane_width: String(s.lane_width), shoulder_width: text(s.shoulder_width),
        median_width: text(s.median_width), crown_pct: text(s.crown_pct) } : emptySection);
      setEnds(p ? { z_start: String(p.z_start), z_end: String(p.z_end) } : { z_start: "", z_end: "" });
      setRows(p ? p.points.map(r => ({ sta: String(r.sta), elev: String(r.elev), curve_length: text(r.curve_length) })) : []);
    }).catch(() => { if (!controller.signal.aborted) setState(undefined); });
    return () => controller.abort();
  }, [id, version]);

  if (!state?.missing.length) return null;
  const need = (part: "section" | "profile") => state.missing.includes(part);
  const useSection = need("section") && Object.values(section).some(v => v.trim());
  const useProfile = need("profile") && !!(ends.z_start.trim() || ends.z_end.trim() || rows.length);
  const problem = useSection && !(Number.isInteger(Number(section.lanes)) && Number(section.lanes) > 0 && Number(section.lane_width) > 0)
    ? "Nhập số làn mỗi chiều và bề rộng làn."
    : useProfile && !(ends.z_start.trim() && ends.z_end.trim()) ? "Nhập cao độ đầu và cuối tuyến."
    : useProfile && rows.length ? profileError(rows, state.length_m) : "";
  const names = state.missing.map(p => p === "section" ? "mặt cắt ngang" : "trắc dọc").join(" và ");
  const complete = !!state.current && state.missing.every(p => state.current?.[p]);

  async function save() {
    setSaving(true); setError("");
    try {
      await postJson(`/drawing/projects/${id}/supplement`, {
        revision: state!.revision, confirmed: true,
        section: useSection ? Object.fromEntries(Object.entries(section).map(([k, v]) => [k, Number(v)])) : null,
        profile: useProfile ? { z_start: Number(ends.z_start), z_end: Number(ends.z_end), points: parseProfile(rows) } : null,
      });
      onSaved();
    } catch (e) { setError(message(e)); }
    finally { setSaving(false); }
  }

  const change = (apply: () => void) => { apply(); setConfirmed(false); };
  return <details className="card supplement" open={!complete} key={state.revision} data-testid="supplement">
    <summary>{complete ? `Sửa ${names} đã khai` : `Bản vẽ không có ${names}. Khai thêm để dựng 3D`}</summary>
    <p className="muted">Lấy số từ hồ sơ của bạn. Số liệu dùng cho cả tuyến và được ghi rõ trong báo cáo là do người dùng khai. Tệp gốc giữ nguyên.</p>
    <fieldset disabled={busy || saving}>
      {need("section") && <div className="site-dims" role="group" aria-label="Mặt cắt ngang">
        {sectionFields.map(([key, label, step]) => <label key={key}>{label}
          <input type="number" min={0} step={step} value={section[key]} onChange={e => change(() => setSection({ ...section, [key]: e.target.value }))} />
        </label>)}
      </div>}
      {need("profile") && <>
        <div className="site-dims" role="group" aria-label="Cao độ hai đầu">
          {([["z_start", "Cao độ đầu (m)"], ["z_end", "Cao độ cuối (m)"]] as const).map(([key, label]) => <label key={key}>{label}
            <input type="number" step="0.01" value={ends[key]} onChange={e => change(() => setEnds({ ...ends, [key]: e.target.value }))} />
          </label>)}
        </div>
        <ProfileTable length={state.length_m} zStart={ends.z_start} zEnd={ends.z_end} rows={rows} onChange={next => change(() => setRows(next))} />
      </>}
      {problem && <p className="msg warning">{problem}</p>}
      <label className="check"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> Tôi đã đối chiếu các số này với hồ sơ.</label>
      <button type="button" className="p" data-testid="supplement-save" disabled={!confirmed || !!problem || !(useSection || useProfile)}
        onClick={() => void save()}>{saving ? "Đang lưu…" : "Lưu và kiểm tra lại"}</button>
    </fieldset>
    {error && <p className="msg error" role="alert">{error}</p>}
  </details>;
}
