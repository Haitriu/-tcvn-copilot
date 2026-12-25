import { useEffect, useState } from "react";
import { Choice, Group } from "./Fields";
import { buildSteps, vn, type StudioModel } from "./model";

export type Drive = { speed: number; lane: number; inside: boolean };

/** Trình tự dựng cầu và lái thử. */
export function BuildPanel({ model, active, station, drive, onBuilt, onDrive }: {
  model: StudioModel; active: boolean; station: number; drive: Drive | null; onBuilt: (ids: Set<string> | null) => void; onDrive: (drive: Drive | null) => void;
}) {
  const steps = buildSteps(model), [step, setStep] = useState<number | null>(null), [playing, setPlaying] = useState(false);
  const at = step === null ? steps.length : Math.min(step, steps.length), count = steps.length;
  useEffect(() => { onBuilt(!active || step === null || at === count ? null : new Set(steps.slice(0, at).flatMap(s => s.ids))); }, [active, step, model]);
  useEffect(() => { if (!active) setPlaying(false); }, [active]);
  useEffect(() => {
    if (!playing) return;
    const timer = setInterval(() => setStep(s => { const next = (s ?? 0) + 1; if (next >= count) setPlaying(false); return Math.min(next, count); }), 900);
    return () => clearInterval(timer);
  }, [playing, count]);
  const lanes = Math.max(1, Math.floor((model.width[1] + (model.one_way ? model.width[0] : 0)) / 3.2));
  return <>
    <Group title="Trình tự dựng cầu">
      <label className="studio-range"><span data-testid="studio-step">{at === 0 ? "Chưa xây" : steps[at - 1].label}</span> <output>{at}/{count}</output>
        <input type="range" aria-label="Bước thi công" min={0} max={count} value={at} disabled={!!drive} onChange={e => { setPlaying(false); setStep(Number(e.target.value)); }}/></label>
      <button type="button" disabled={!!drive} onClick={() => { if (!playing && at === count) setStep(0); setPlaying(!playing); }}>{playing ? "Dừng" : "Xem từng bước"}</button>
      <p className="studio-hint">Thứ tự minh họa, không phải biện pháp thi công.</p>
    </Group>
    <Group title="Lái thử qua cầu">
      {!drive ? <button type="button" className="p" onClick={() => { setPlaying(false); setStep(null); onDrive({ speed: 40, lane: 0, inside: false }); }}>Bắt đầu lái</button> : <>
        <p className="studio-hint" role="status">Đang ở lý trình {vn(station, 0)} m</p>
        <label className="studio-range">Tốc độ <output>{drive.speed} km/h</output>
          <input type="range" min={0} max={100} step={5} value={drive.speed} onChange={e => onDrive({ ...drive, speed: Number(e.target.value) })}/></label>
        {lanes > 1 && <Choice label="Làn" value={String(drive.lane)} options={Array.from({ length: lanes }, (_, i) => [String(i), `Làn ${i + 1}`] as const)} onChange={v => onDrive({ ...drive, lane: Number(v) })}/>}
        <Choice label="Chỗ nhìn" value={drive.inside ? "in" : "out"} options={[["out", "Sau xe"], ["in", "Trong xe"]]} onChange={v => onDrive({ ...drive, inside: v === "in" })}/>
        <button type="button" onClick={() => onDrive(null)}>Dừng lái</button>
      </>}
    </Group>
  </>;
}
