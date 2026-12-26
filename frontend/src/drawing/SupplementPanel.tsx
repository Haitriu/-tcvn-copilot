import { useEffect, useState } from "react";
import { postJson, request } from "../api";
import { SectionRead } from "./SectionRead";
import { parseProfile, profileError, ProfileTable, type ProfileRow } from "./ProfileTable";
import { leftLabel, OneWay, parseSide, RightSide, sideError, type Side } from "./RightSide";
import { parseSections, SectionChanges, sectionsError, type SectionRow } from "./SectionChanges";

type Section = { lanes: number; lane_width: number; shoulder_width: number; median_width: number; crown_pct: number; one_way?: boolean; right?: { lanes: number; lane_width: number; shoulder_width: number } | null };
type Profile = { z_start: number; z_end: number; points: { sta: number; elev: number; curve_length: number | null }[] };
type Strip = { start: number; end: number; slope_pct: number };
type Drawn = { sta: number; count: number; varies: boolean; outward: boolean; surfaces: { name: string; left: Strip[]; right: Strip[] }[] };
type State = {
  revision: string; missing: ("section" | "profile")[]; length_m: number;
  current: { section: Section | null; section_changes: (Omit<Section, "crown_pct"> & { sta: number; taper?: number })[]; profile: Profile | null } | null; drawn: Drawn | null;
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
const sideText = (r: Section["right"]): Side | null => r ? { lanes: String(r.lanes), lane_width: String(r.lane_width), shoulder_width: text(r.shoulder_width) } : null;
const message = (e: unknown) => e instanceof Error && !(e instanceof TypeError) ? e.message : "Không kết nối được máy chủ.";

const vn = (v: number) => v.toLocaleString("vi-VN", { maximumFractionDigits: 2 });
const strips = (list: Strip[]) => list.length
  ? list.map((s, i) => <div key={i}>{vn(s.start)}–{vn(s.end)} m: {vn(s.slope_pct)}%</div>) : "không ghi";

/** Tệp ghi bề rộng và độ dốc nhưng không ghi dải nào là làn hay lề, nên chỉ hiện để đối chiếu, không tự điền. */
function DrawnSection({ drawn }: { drawn: Drawn }) {
  return <div className="drawn-section" data-testid="drawn-section">
    <b>Mặt cắt ghi trong tệp, tại lý trình {vn(drawn.sta)} m</b>
    <p className="muted">Khoảng cách tính từ tim. Tệp không ghi dải nào là làn xe, lề hay mái, bạn đối chiếu rồi tự điền bên dưới.
      {drawn.varies && ` Tệp có ${drawn.count} mặt cắt và chúng không giống nhau.`}
      {drawn.outward ? " Dốc âm là thấp dần ra mép." : " Dấu của dốc theo phần mềm đã xuất tệp, hãy đối chiếu với bản vẽ."}</p>
    <table><thead><tr><th>Mặt</th><th>Trái, dốc</th><th>Phải, dốc</th></tr></thead>
      <tbody>{drawn.surfaces.map((s, i) => <tr key={i}><th scope="row">{s.name}</th><td>{strips(s.left)}</td><td>{strips(s.right)}</td></tr>)}</tbody></table>
  </div>;
}

/** Bản vẽ không ghi mặt cắt hoặc trắc dọc: người dùng khai để dựng được 3D. Tệp gốc giữ nguyên. */
export function SupplementPanel({ id, version, busy, onSaved }: {
  id: string; version: unknown; busy: boolean; onSaved: () => void;
}) {
  const [state, setState] = useState<State>();
  const [section, setSection] = useState(emptySection);
  const [right, setRight] = useState<Side | null>(null);
  const [oneWay, setOneWay] = useState(false);
  const [changes, setChanges] = useState<SectionRow[]>([]);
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
      setRight(sideText(s?.right));
      setOneWay(!!s?.one_way);
      setChanges((next.current?.section_changes ?? []).map(c => ({ sta: String(c.sta), lanes: String(c.lanes), lane_width: String(c.lane_width),
        shoulder_width: text(c.shoulder_width), median_width: text(c.median_width), taper: text(c.taper), right: sideText(c.right) })));
      setEnds(p ? { z_start: String(p.z_start), z_end: String(p.z_end) } : { z_start: "", z_end: "" });
      setRows(p ? p.points.map(r => ({ sta: String(r.sta), elev: String(r.elev), curve_length: text(r.curve_length) })) : []);
    }).catch(() => { if (!controller.signal.aborted) setState(undefined); });
    return () => controller.abort();
  }, [id, version]);

  if (!state?.missing.length) return null;
  const need = (part: "section" | "profile") => state.missing.includes(part);
  const useSection = need("section") && (!oneWay && changes.length > 0 || Object.values(section).some(v => v.trim()));
  const useProfile = need("profile") && !!(ends.z_start.trim() || ends.z_end.trim() || rows.length);
  const problem = useSection && !(Number.isInteger(Number(section.lanes)) && Number(section.lanes) > 0 && Number(section.lane_width) > 0)
    ? `Nhập ${oneWay ? "tổng số làn" : "số làn mỗi chiều"} và bề rộng làn.`
    : useSection && !oneWay && sideError(right) ? "Sửa phần bên phải ở trên."
    : useSection && !oneWay && sectionsError(changes, state.length_m) ? "Sửa chỗ đổi mặt cắt ở trên."
    : useProfile && !(ends.z_start.trim() && ends.z_end.trim()) ? "Nhập cao độ đầu và cuối tuyến."
    : useProfile && rows.length ? profileError(rows, state.length_m) : "";
  const names = state.missing.map(p => p === "section" ? "mặt cắt ngang" : "trắc dọc").join(" và ");
  const complete = !!state.current && state.missing.every(p => state.current?.[p]);

  async function save() {
    setSaving(true); setError("");
    try {
      await postJson(`/drawing/projects/${id}/supplement`, {
        revision: state!.revision, confirmed: true,
        section: useSection ? { ...Object.fromEntries(Object.entries(section).map(([k, v]) => [k, oneWay && k === "median_width" ? 0 : Number(v)])), one_way: oneWay, right: oneWay ? null : parseSide(right) } : null,
        section_changes: useSection && !oneWay ? parseSections(changes) : [],
        profile: useProfile ? { z_start: Number(ends.z_start), z_end: Number(ends.z_end), points: parseProfile(rows) } : null,
      });
      onSaved();
    } catch (e) { setError(message(e)); }
    finally { setSaving(false); }
  }

  const change = (apply: () => void) => { apply(); setConfirmed(false); };
  return <details className="card supplement" open={!complete} key={state.revision} data-testid="supplement">
    <summary>{complete ? `Sửa ${names} đã khai` : `Bản vẽ ${state.drawn ? "chưa ghi đủ" : "không có"} ${names}. Khai thêm để dựng 3D`}</summary>
    <p className="muted">Lấy số từ hồ sơ của bạn. Số liệu được ghi rõ trong báo cáo là do người dùng khai. Tệp gốc giữ nguyên.</p>
    {state.drawn && <DrawnSection drawn={state.drawn} />}
    <fieldset disabled={busy || saving}>
      {need("section") && <SectionRead id={id} onUse={s => change(() => {
        setOneWay(false); setRight(s.right);
        setSection(d => ({ ...d, lanes: s.lanes, lane_width: s.lane_width, shoulder_width: s.shoulder_width, median_width: s.median_width }));
      })} />}
      {need("section") && <OneWay on={oneWay} onChange={next => change(() => setOneWay(next))} />}
      {need("section") && <div className="site-dims" role="group" aria-label="Mặt cắt ngang">
        {sectionFields.filter(([key]) => !(oneWay && key === "median_width")).map(([key, label, step]) => <label key={key}>{leftLabel(label, right, oneWay)}
          <input type="number" min={0} step={step} value={section[key]} onChange={e => change(() => setSection({ ...section, [key]: e.target.value }))} />
        </label>)}
      </div>}
      {need("section") && !oneWay && <RightSide left={section} right={right} onChange={next => change(() => setRight(next))} />}
      {need("section") && !oneWay && <SectionChanges first={{ ...section, right }} length={state.length_m} rows={changes} onChange={next => change(() => setChanges(next))} />}
      {need("profile") && <>
        <div className="site-dims" role="group" aria-label="Cao độ hai đầu">
          {([["z_start", "Cao độ đầu (m)"], ["z_end", "Cao độ cuối (m)"]] as const).map(([key, label]) => <label key={key}>{label}
            <input type="number" step="0.01" value={ends[key]} onChange={e => change(() => setEnds({ ...ends, [key]: e.target.value }))} />
          </label>)}
        </div>
        <ProfileTable id={id} onRead={p => change(() => { setRows(p.rows); setEnds({ z_start: p.zStart, z_end: p.zEnd }); })} length={state.length_m} zStart={ends.z_start} zEnd={ends.z_end} rows={rows} onChange={next => change(() => setRows(next))} />
      </>}
      {problem && <p className="msg warning">{problem}</p>}
      <label className="check"><input type="checkbox" checked={confirmed} onChange={e => setConfirmed(e.target.checked)} /> Tôi đã đối chiếu các số này với hồ sơ.</label>
      <button type="button" className="p" data-testid="supplement-save" disabled={!confirmed || !!problem || !(useSection || useProfile)}
        onClick={() => void save()}>{saving ? "Đang lưu…" : "Lưu và kiểm tra lại"}</button>
    </fieldset>
    {error && <p className="msg error" role="alert">{error}</p>}
  </details>;
}
