import { useEffect, useRef, useState } from "react";
import { request } from "../api";
import type { Drawing } from "./api";
import { projectPath, type BridgeFile } from "./bridge";
import { metres } from "./ProfileChart";

export const sides = {
  forward: "Ngang · giữ phía tăng", back: "Ngang · giữ phía giảm",
  left: "Dọc · giữ bên trái", right: "Dọc · giữ bên phải",
  up: "Bằng · giữ phía trên", down: "Bằng · giữ phía dưới",
};
export type Side = keyof typeof sides;
export type Mark = { station: number; side: Side };
export const horizontal = (side: Side) => side==="up" || side==="down";
export const angle = (side: Side) => ({forward:0,back:Math.PI,left:-Math.PI/2,right:Math.PI/2,up:0,down:0})[side];

type Context = { id: string; drawing: Drawing; bridge: BridgeFile | null };
type Props = Context & {
  start: number; end: number; current: Mark; marks: Mark[];
  onChange: (m:Mark)=>void; onMarks: (marks:Mark[])=>void;
};

// Chỉ lưu tham số hiển thị trong thẻ hiện tại. Cầu có thể đổi trên cùng tệp tuyến.
async function signature({id,drawing,bridge}: Context, signal: AbortSignal) {
  const rows = await request<{current:boolean;id:string;sha256:string}[]>(projectPath(id)+"/revisions", {signal});
  const active = rows.filter(r=>r.current);
  if (active.length!==1 || !active[0].id || !active[0].sha256) throw Error();
  const data = JSON.stringify([active[0].id,active[0].sha256,drawing.model,bridge && [
    bridge.id,bridge.declaration,bridge.line,bridge.ground,bridge.lon,bridge.lat,bridge.height,bridge.convergence,
  ]]);
  const hash = await crypto.subtle.digest("SHA-256",new TextEncoder().encode(data));
  return Array.from(new Uint8Array(hash), b=>b.toString(16).padStart(2,"0")).join("");
}

export function SectionTools(props:Props) {
  const {id,drawing,bridge,start,end,current,marks,onChange,onMarks}=props;
  const [draft,setDraft]=useState<string>();
  const [notice,setNotice]=useState("");
  const [busy,setBusy]=useState(false);
  const op=useRef<AbortController>();
  useEffect(()=>{
    setNotice(""); setBusy(false); setDraft(undefined);
    return ()=>op.current?.abort();
  },[id,drawing,bridge]);
  useEffect(()=>setDraft(undefined),[current.station]);

  const valid = (v:number)=>Number.isFinite(v) && v>=start && v<=end;
  function commit() {
    if (draft===undefined) return;
    const v=draft.trim().replace(",",".");
    if (!/^[+-]?(?:\d+\.?\d*|\.\d+)$/.test(v) || !valid(Number(v))) {
      setNotice("Ngoài phạm vi hoặc sai định dạng. Nhập từ "+metres(start,3)+" đến "+metres(end,3)+" m.");
    } else {
      setNotice("");
      onChange({...current,station:Number(v)});
    }
    setDraft(undefined);
  }

  async function pair(save:boolean) {
    const key="tcvn:cuts:1:"+id;
    op.current?.abort();
    const controller=new AbortController();
    op.current=controller;
    setBusy(true); setNotice("");
    try {
      const sig=await signature(props,controller.signal);
      if (controller.signal.aborted) return;
      if (save) {
        sessionStorage.setItem(key,JSON.stringify({sig,marks}));
        setNotice("Đã lưu A–A và B–B trong thẻ này.");
      } else {
        const raw=sessionStorage.getItem(key);
        if (!raw) return setNotice("Chưa có cặp dấu cắt đã lưu trong thẻ này.");
        const saved=JSON.parse(raw);
        if (saved.sig!==sig) return setNotice("Không mở được vì khác phiên bản tuyến hoặc khai báo cầu.");
        if (!Array.isArray(saved.marks) || saved.marks.length!==2 ||
            saved.marks.some((m:Mark)=>!valid(m.station) || typeof m.side!=="string" || !Object.prototype.hasOwnProperty.call(sides,m.side))) throw Error();
        onMarks(saved.marks);
        onChange(saved.marks[0]);
        setNotice("Đã mở A–A và B–B từ phiên đã lưu.");
      }
    } catch {
      if (!controller.signal.aborted) setNotice("Không xác nhận được phiên bản hoặc bộ nhớ phiên. Giữ nguyên dấu cắt.");
    } finally { if (!controller.signal.aborted) setBusy(false); }
  }
  const posts=drawing.km_posts.filter(p=>valid(p.station));
  return <div className="section-tools">
    <div className="section-line">
      <label className="vis-station">Lý trình
        <input aria-label="Lý trình xem mặt cắt" type="range" min={start} max={end} step="any" value={current.station}
          onChange={e=>onChange({...current,station:Number(e.target.value)})}/>
      </label>
      <label className="section-number">
        <input aria-label="Nhập lý trình (m)" inputMode="decimal" value={draft??String(Number(current.station.toFixed(3))).replace(".",",")}
          onChange={e=>setDraft(e.target.value)} onBlur={commit}
          onKeyDown={e=>{
            if(e.key==="Enter"){e.preventDefault();commit();}
            if(e.key==="Escape" && draft!==undefined){e.stopPropagation();setDraft(undefined);}
          }}/> m
      </label>
      <select aria-label="Cọc trên tuyến" disabled={!posts.length} value="" onChange={e=>onChange({...current,station:Number(e.target.value)})}>
        <option value="" disabled>{posts.length?"Đến cọc":"Thiếu cọc"}</option>
        {posts.map((p,i)=><option key={i} value={p.station}>{p.label} · {metres(p.station,3)} m</option>)}
      </select>
      <select aria-label="Hướng giữ lại" value={current.side} onChange={e=>onChange({...current,side:e.target.value as Side})}>
        {Object.entries(sides).map(([value,name])=><option key={value} value={value}>{name}</option>)}
      </select>
    </div>
    <div className="section-marks">
      {marks.map((m,i)=>{
        const label=i?"B–B":"A–A";
        return <span key={label}>
          <button aria-label={label} aria-pressed={m.station===current.station && m.side===current.side}
            title={sides[m.side]} onClick={()=>onChange(m)}>{label} <small>{metres(m.station,3)} m</small></button>
          <button aria-label={"Đặt "+label} title={"Gán cọc và hướng hiện tại cho "+label}
            onClick={()=>{onMarks(marks.map((v,j)=>i===j?current:v));setNotice("");}}>Đặt</button>
        </span>;
      })}
      <span className="section-session">
        <button disabled={busy} title="Lưu trong thẻ trình duyệt này" onClick={()=>void pair(true)}>Lưu A/B</button>
        <button disabled={busy} onClick={()=>void pair(false)}>Mở A/B</button>
      </span>
    </div>
    {notice && <div className="section-notice" role="status">{notice}</div>}
  </div>;
}
