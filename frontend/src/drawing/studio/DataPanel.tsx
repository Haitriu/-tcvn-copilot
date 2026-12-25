import { useEffect, useRef, useState } from "react";
import licence from "occt-import-js/dist/license.occt-import-js.txt?url";
import { download } from "../../api";
import type { BridgeDeclaration } from "../bridge";
import { BridgeCost } from "./BridgeCost";
import { Check, Choice, Group, Num } from "./Fields";
import { problem, studioApi, vn, type StudioModel, type Version, type XYZ } from "./model";
import type { Stage } from "./stage";

const names: Record<string, string> = { deck: "Kết cấu nhịp", stem: "Thân trụ", cap: "Xà mũ trụ", abutment: "Mố", approach: "Cầu dẫn (khối đắp)", barrier: "Lan can", footing: "Bệ móng", pile: "Cọc" };

function quantities(model: StudioModel) {
  const rows = new Map<string, { name: string; count: number; volume: number }>();
  for (const p of model.pieces) {
    const key = p.kind === "pier" ? p.part || "stem" : p.kind, row = rows.get(key) ?? { name: names[key], count: 0, volume: 0 };
    row.count++; row.volume += p.volume_m3; rows.set(key, row);
  }
  return [...rows.entries()].map(([key, r]) => ({ key, ...r }));
}

/** Đọc tệp 3D ngay trong trình duyệt, không gửi lên máy chủ. */
async function read(file: File) {
  const THREE = await import("three"), kind = file.name.toLowerCase().split(".").pop(), data = await file.arrayBuffer();
  if (kind === "stl") {
    const { STLLoader } = await import("three/addons/loaders/STLLoader.js");
    const geometry = new STLLoader().parse(data);
    geometry.computeVertexNormals();
    return new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: 0x7ba7c7, roughness: .7 }));
  }
  if (kind === "3mf") { const { ThreeMFLoader } = await import("three/addons/loaders/3MFLoader.js"); return new ThreeMFLoader().parse(data); }
  if (kind === "obj") { const { OBJLoader } = await import("three/addons/loaders/OBJLoader.js"); return new OBJLoader().parse(new TextDecoder().decode(data)); }
  if (kind === "glb" || kind === "gltf") { const { GLTFLoader } = await import("three/addons/loaders/GLTFLoader.js"); return (await new GLTFLoader().parseAsync(data, "")).scene; }
  throw new Error("Chỉ mở được tệp STEP, STL, 3MF, OBJ và GLB.");
}

function Reference({ stage, model }: { stage: Stage; model: StudioModel }) {
  const middle = (model.joints[0].sta + model.joints[model.joints.length - 1].sta) / 2;
  const [name, setName] = useState(""), [error, setError] = useState(""), [size, setSize] = useState<XYZ | null>(null);
  const [o, setO] = useState({ unit: 1, turn: 0, sta: middle, side: 20, up: 0, standing: false });
  const [solids, setSolids] = useState(0), [reading, setReading] = useState(""), reader = useRef<AbortController>();
  useEffect(() => { if (name) setSize(stage.moveReference(o)); }, [o, name]);
  useEffect(() => () => reader.current?.abort(), []);
  const open = async (file?: File) => {
    if (!file) return;
    reader.current?.abort();
    const { signal } = reader.current = new AbortController();
    setError(""); setReading(file.name);
    try {
      const kind = file.name.toLowerCase().split(".").pop()!, step = kind === "step" || kind === "stp";
      if (file.size > (step ? 60e6 : 150e6)) throw new Error(`Tệp lớn hơn ${step ? 60 : 150} MB.`);
      const { object, solids } = step ? await (await import("./step")).readStep(await file.arrayBuffer(), signal) : { object: await read(file), solids: 0 };
      if (signal.aborted) return;
      stage.setReference(object); setSolids(solids);
      const next = { ...o, sta: middle, unit: kind === "stl" || kind === "3mf" ? .001 : 1, standing: kind === "glb" || kind === "gltf" };
      setO(next); setName(file.name); setSize(stage.moveReference(next)); stage.lookAtReference();
    } catch (e) {
      if (signal.aborted) return;
      setError(e instanceof Error && /^(Chỉ|Tệp|Không|Máy) /.test(e.message) ? e.message : "Không đọc được tệp này. Tệp có thể bị hỏng.");
    } finally { if (reader.current?.signal === signal) setReading(""); }
  };
  return <Group title="Đặt mô hình khác cạnh cầu" open={!!name}>
    <label className="studio-file">Chọn tệp STEP, STL, 3MF, OBJ hoặc GLB<input type="file" accept=".step,.stp,.stl,.3mf,.obj,.glb,.gltf" data-testid="studio-reference" onChange={e => { void open(e.target.files?.[0]); e.target.value = ""; }}/></label>
    {reading && <p role="status">Đang đọc {reading}… Tệp STEP lớn có thể mất vài chục giây. <button type="button" onClick={() => { reader.current?.abort(); setReading(""); }}>Dừng đọc</button></p>}
    {error && <p className="msg bad" role="alert">{error}</p>}
    {name && <>
      <p className="studio-hint" data-testid="studio-reference-size">{name}{size && ` · ${size.map(v => vn(v)).join(" × ")} m`}{solids > 0 && ` · ${vn(solids)} khối`}</p>
      {solids > 0 ? <p className="studio-hint">Kích thước lấy theo đơn vị ghi trong tệp STEP.</p> : <Choice label="Đơn vị trong tệp" value={String(o.unit)} options={[["0.001", "mm"], ["0.01", "cm"], ["1", "m"]]} onChange={v => setO({ ...o, unit: Number(v) })}/>}
      <Num label="Lý trình" step={1} value={o.sta} signed onChange={sta => setO({ ...o, sta })}/>
      <Num label="Lệch khỏi tim" step={1} value={o.side} signed onChange={side => setO({ ...o, side })}/>
      <Num label="Nâng khỏi nền" step={.5} value={o.up} signed onChange={up => setO({ ...o, up })}/>
      <Num label="Xoay" unit="độ" step={15} value={o.turn} signed onChange={turn => setO({ ...o, turn })}/>
      <Check label="Tệp có trục Y hướng lên" value={o.standing} onChange={standing => setO({ ...o, standing })}/>
      <button type="button" onClick={() => { stage.setReference(null); setName(""); setSize(null); }}>Bỏ mô hình này</button>
    </>}
    <p className="studio-hint">Chỉ để nhìn và so kích thước. Tệp ở lại trong trình duyệt, không được lưu và không tham gia kiểm giao cắt. Bộ đọc STEP: <a href="https://github.com/kovacsv/occt-import-js" target="_blank" rel="noreferrer">occt-import-js</a> (<a href={licence} target="_blank" rel="noreferrer">LGPL-2.1</a>).</p>
  </Group>;
}

export function DataPanel({ id, form, model, stage, saved, active, onRestore }: {
  id: string; form: BridgeDeclaration | null; model: StudioModel; stage: Stage; saved: number; active: boolean; onRestore: (form: BridgeDeclaration) => void;
}) {
  const [scale, setScale] = useState("200"), [busy, setBusy] = useState(""), [error, setError] = useState(""), [versions, setVersions] = useState<Version[]>([]);
  const rows = quantities(model), concrete = rows.filter(r => r.key !== "approach").reduce((t, r) => t + r.volume, 0);
  useEffect(() => {
    if (!active) return;
    const abort = new AbortController();
    studioApi(id).versions(abort.signal).then(setVersions).catch(() => undefined);
    return () => abort.abort();
  }, [id, saved, active]);
  const save = async (kind: "stl" | "3mf" | "step" | "png") => {
    setBusy(kind); setError("");
    try {
      const blob = kind === "png" ? await stage.picture() : await studioApi(id).file(form, kind, Number(scale));
      if (!blob) throw new Error("Trình duyệt không lưu được ảnh.");
      download(blob, kind === "png" || kind === "step" ? `cau.${kind}` : `cau-1-${scale}.${kind}`);
    } catch (e) { setError(problem(e)); }
    finally { setBusy(""); }
  };
  const csv = () => download(new Blob(["\ufeffBộ phận;Số lượng;Thể tích (m3)\n" + rows.map(r => `${r.name};${r.count};${r.volume.toFixed(3).replace(".", ",")}`).join("\n")], { type: "text/csv" }), "khoi-luong.csv");
  return <>
    <Group title="Khối lượng">
      <table data-testid="studio-quantities"><thead><tr><th>Bộ phận</th><th>Số</th><th>Thể tích (m³)</th></tr></thead>
        <tbody>{rows.map(r => <tr key={r.key}><td>{r.name}</td><td>{r.count}</td><td>{vn(r.volume, 1)}</td></tr>)}
          <tr><th colSpan={2}>Cộng, không kể khối đắp</th><th>{vn(concrete, 1)}</th></tr></tbody></table>
      <p className="studio-hint">Tính từ hình khối. Chưa có cốt thép, cáp, gối cầu và hao hụt. Chỗ các khối lồng nhau được tính hai lần.</p>
      <button type="button" onClick={csv}>Tải bảng CSV</button>
    </Group>
    <BridgeCost id={id} form={form} model={model} onUse={onRestore}/>
    <Group title="Tải mô hình">
      <Choice label="Tỉ lệ in 3D" value={scale} options={[["100", "1:100"], ["200", "1:200"], ["500", "1:500"]]} onChange={setScale}/>
      <div className="studio-actions">
        <button type="button" disabled={!!busy} onClick={() => void save("stl")}>STL để in 3D</button>
        <button type="button" disabled={!!busy} onClick={() => void save("3mf")}>3MF để in 3D</button>
        <button type="button" disabled={!!busy} onClick={() => void save("step")}>STEP mở bằng CAD</button>
        <button type="button" disabled={!!busy} onClick={() => void save("png")}>Ảnh góc nhìn này</button>
      </div>
      <p className="studio-hint">STL và 3MF thu nhỏ theo tỉ lệ đã chọn, đơn vị mm. STEP giữ kích thước thật.</p>
      {busy && <p role="status">Đang tạo tệp…</p>}
      {error && <p className="msg bad" role="alert">{error}</p>}
    </Group>
    {versions.length > 0 && <Group title={`Các lần đã lưu (${versions.length})`} open={false}>
      <ul className="studio-versions">{versions.map(v => <li key={v.revision}>
        <span>{new Date(v.declared_at).toLocaleString("vi-VN", { dateStyle: "short", timeStyle: "short" })}<small>{v.form.spans.length} nhịp, {vn(v.form.spans.reduce((t, s) => t + (s.length ?? 0), 0))} m · {v.declared_by}{v.current && " · đang dùng"}</small></span>
        <button type="button" onClick={() => onRestore(v.form)}>Mở lại</button></li>)}</ul>
    </Group>}
    <Reference stage={stage} model={model}/>
  </>;
}
