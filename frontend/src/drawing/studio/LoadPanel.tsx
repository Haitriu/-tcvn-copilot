import { useEffect, useMemo, useRef, useState } from "react";
import type { BridgeDeclaration } from "../bridge";
import { Choice, Num } from "./Fields";
import { heatCss } from "./look";
import { problem, studioApi, vn, type StrengthInput, type StrengthResult } from "./model";
import type { Field } from "./stage";

type Draft = { [K in keyof StrengthInput]: K extends "scheme" ? StrengthInput["scheme"] : number | null };
const blank: Draft = { scheme: "simple", e_mpa: null, density_kn_m3: null, dead_kn_m: null, live_kn_m: null, truck_kn: null };
// Số tròn để thử, không trích từ tiêu chuẩn nào.
const assumed: Draft = { scheme: "simple", e_mpa: 34000, density_kn_m3: 25, dead_kn_m: 40, live_kn_m: 20, truck_kn: 300 };

/** Ước tính uốn: người dùng nhập tải, máy chủ tính, hình đổi màu và võng phóng đại. */
export function LoadPanel({ id, form, active, onField }: {
  id: string; form: BridgeDeclaration | null; active: boolean; onField: (field: Field | null) => void;
}) {
  const [given, setGiven] = useState<Draft>(blank);
  const [result, setResult] = useState<StrengthResult | null>(null);
  const [error, setError] = useState("");
  const [show, setShow] = useState<"tension" | "sag">("tension");
  const [boost, setBoost] = useState(1);
  const [truck, setTruck] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  const [guess, setGuess] = useState<Set<keyof Draft>>(new Set());
  const report = useRef(onField);
  report.current = onField;
  const ready = given.e_mpa !== null && given.density_kn_m3 !== null;

  useEffect(() => {
    if (!active || !ready) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      studioApi(id).strength(form, { ...given, dead_kn_m: given.dead_kn_m ?? 0, live_kn_m: given.live_kn_m ?? 0, truck_kn: given.truck_kn ?? 0 } as StrengthInput, abort.signal)
        .then(r => { setResult(r); setError(""); setTruck(t => r.truck_sta.length ? Math.min(t ?? Math.floor(r.truck_sta.length / 2), r.truck_sta.length - 1) : null); })
        .catch(e => { if (!abort.signal.aborted) { setResult(null); setError(problem(e)); } });
    }, 250);
    return () => { clearTimeout(timer); abort.abort(); };
  }, [id, form, given, active, ready]);

  const auto = useMemo(() => {
    if (!result) return 1;
    const worst = Math.max(...result.deflection_mm.map(Math.abs)), longest = Math.max(...result.spans.map(s => s.length));
    return worst > 0 ? longest * 1000 * .035 / worst : 1; // võng lớn nhất hiện bằng 3,5% chiều dài nhịp
  }, [result]);
  const values = result && (show === "tension" ? result.tension_mpa : result.deflection_mm.map(v => Math.max(0, v)));
  const top = values ? Math.max(...values, 1e-9) : 1;

  useEffect(() => {
    if (!active || !result || !values) { report.current(null); return; }
    report.current({ sta: result.sta, sag: truck !== null ? result.truck_deflection_mm[truck] : result.deflection_mm, value: values, top,
      scale: auto * boost, truck: truck !== null ? result.truck_sta[truck] : null });
  }, [active, result, show, boost, truck, auto]);
  useEffect(() => { if (!active) setPlaying(false); }, [active]);
  useEffect(() => {
    if (!playing || !result?.truck_sta.length) return;
    const timer = setInterval(() => setTruck(t => ((t ?? 0) + 1) % result.truck_sta.length), 110);
    return () => clearInterval(timer);
  }, [playing, result]);

  const put = (key: keyof Draft) => (v: number) => { setGuess(old => new Set([...old].filter(k => k !== key))); setGiven(g => ({ ...g, [key]: v })); };
  return <>
    <p className="studio-hint">Ước tính uốn của dầm để so các phương án. <strong>Không phải tính toán kết cấu</strong> và không kết luận cầu đủ bền. Cầu bê tông thật có cáp dự ứng lực nén trước, tải xe lệch về một phía và chịu xoắn, các phần đó chưa tính ở đây. Ứng suất thật có thể thấp hơn hoặc cao hơn số này.</p>
    <Choice label="Sơ đồ kết cấu" value={given.scheme} options={[["simple", "Nhịp rời"], ["continuous", "Nhịp liên tục"]]} onChange={scheme => setGiven(g => ({ ...g, scheme }))}/>
    <Num label="Mô đun đàn hồi" unit="MPa" step={500} value={given.e_mpa} onChange={put("e_mpa")}/>
    <Num label="Trọng lượng riêng" unit="kN/m³" step={.5} min={0} value={given.density_kn_m3} onChange={put("density_kn_m3")}/>
    <Num label="Lớp phủ, lan can" unit="kN/m" step={5} min={0} value={given.dead_kn_m} onChange={put("dead_kn_m")}/>
    <Num label="Tải rải đều" unit="kN/m" step={5} min={0} value={given.live_kn_m} onChange={put("live_kn_m")}/>
    <Num label="Một xe tải" unit="kN" step={50} min={0} value={given.truck_kn} onChange={put("truck_kn")}/>
    {!ready && <button type="button" className="p" onClick={() => { setGuess(new Set(["e_mpa", "density_kn_m3", "dead_kn_m", "live_kn_m", "truck_kn"])); setGiven({ ...assumed, scheme: given.scheme }); }}>Điền số giả định</button>}
    {guess.size > 0 && <p className="msg warning">{guess.size === 5 ? "Các số trên" : `Còn ${guess.size} số`} là số giả định để thử, không lấy từ tiêu chuẩn. Hãy thay bằng số của hồ sơ.</p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {result && <div data-testid="studio-strength">
      <Choice label="Tô màu theo" value={show} options={[["tension", "Ứng suất kéo"], ["sag", "Độ võng"]]} onChange={setShow}/>
      <div className="studio-legend"><i style={{ background: heatCss }}/><span>0</span><span>{vn(top)} {show === "tension" ? "MPa" : "mm"}</span></div>
      <label className="studio-range">Phóng đại độ võng <output>{vn(auto * boost, 0)} lần</output>
        <input type="range" min={0} max={2} step={.05} value={boost} onChange={e => setBoost(Number(e.target.value))}/></label>
      {result.truck_sta.length > 0 && truck !== null && <label className="studio-range">Vị trí xe tải <output>{vn(result.truck_sta[truck], 1)} m</output>
        <input type="range" min={0} max={result.truck_sta.length - 1} value={truck} onChange={e => { setPlaying(false); setTruck(Number(e.target.value)); }}/>
        <button type="button" onClick={() => setPlaying(!playing)}>{playing ? "Dừng xe" : "Cho xe chạy"}</button></label>}
      <div className="scroll"><table><thead><tr><th>Nhịp</th><th>Võng (mm)</th><th>Dài/võng</th><th>Mô men (kNm)</th><th>Kéo (MPa)</th></tr></thead>
        <tbody>{result.spans.map(s => <tr key={s.index}><td>{s.index + 1}</td><td>{vn(s.deflection_mm, 1)}</td><td>{s.ratio ? vn(s.ratio, 0) : "–"}</td>
          <td>{vn(s.moment_max_knm, 0)}{s.moment_min_knm < -1 && <><br/>{vn(s.moment_min_knm, 0)}</>}</td><td>{vn(s.tension_mpa)}</td></tr>)}</tbody></table></div>
      <ul className="studio-notes">{result.notes.map(n => <li key={n}>{n}</li>)}</ul>
    </div>}
  </>;
}
