import { useId, useState } from "react";
import type { Drawing, Violation } from "./api";
import type { BridgeFile } from "./bridge";
import { angle, horizontal as isLevel, sides, type Mark, type Side } from "./SectionTools";
import { metres, profileAt } from "./ProfileChart";
import { CrossSectionDrawing, downloadSection, useCrossSection } from "./CrossSection";
import { LongSectionDrawing, downloadLongSection, useLongSection } from "./LongSection";

type Element = { name: string; side: string; width: number; width_end?: number | null; count?: number | null };
type Section = { sta_from: number; sta_to: number; elements: Element[] };
export type Line = { sta_start: number; length: number; type?: string; start?: number[]; bearing_deg?: number; radius?: number; dir?: string; A?: number };
type Props = {
  id: string; drawing: Drawing; bridge: BridgeFile | null; station: number; cuts: Mark[]; side: Side;
  view: string; setView: (view:string)=>void;
  violations: Violation[]; selected?: string; onSelect: (id: string) => void;
  onSpan: (index: number) => void; onCut: (mark: Mark) => void; onPick: (id: string) => void;
};

export function limits(drawing: Drawing) {
  const { horizontal, start_station } = drawing.model.alignment;
  const last = horizontal[horizontal.length - 1];
  return [start_station, last ? last.sta_start + last.length : start_station];
}

export function spansOf(bridge: BridgeFile | null) {
  const form = bridge?.declaration;
  if (!form || form.sta_from === null || form.spans.some(s => !s.length)) return [];
  let start = form.sta_from;
  return form.spans.map(s => {
    const from = start;
    start += s.length!;
    return { ...s, from, to: start };
  });
}

/** Độ cong đầu yếu tố (dương là rẽ phải) và mức đổi theo mỗi mét, cùng quy ước với máy chủ. */
function bend(lines: Line[], i: number): [number, number] | undefined {
  const e = lines[i], sign = (l: Line) => l.dir === "right" ? 1 : -1;
  if (e.type === "line") return [0, 0];
  if (e.type === "arc") return e.radius ? [sign(e)/e.radius, 0] : undefined;
  const before = lines[i-1]?.type === "arc", after = lines[i+1]?.type === "arc";
  if (!e.A || before === after) return;
  const rate = sign(lines[before ? i-1 : i+1])/e.A**2;
  return before ? [rate*e.length, -rate] : [0, rate];
}

/** Tọa độ lưới và phương vị (rad) tại lý trình: đi từ đoạn thẳng gần nhất phía trước qua cung và clothoid. */
export function gridPoint(lines: Line[], sta: number) {
  const at = lines.findIndex(l => l.sta_start <= sta && sta <= l.sta_start + l.length);
  let i = at;
  while (i >= 0 && !(lines[i].type === "line" && lines[i].start && lines[i].bearing_deg !== undefined)) i--;
  if (i < 0) return;
  let [x, y] = lines[i].start!, b = lines[i].bearing_deg!*Math.PI/180;
  for (; i <= at; i++) {
    const k = bend(lines, i), d = i === at ? sta - lines[i].sta_start : lines[i].length;
    if (!k) return;
    // Simpson: mỗi bước quay không quá 0,1 rad nên sai số không đáng kể; đoạn thẳng chỉ cần một bước.
    const n = Math.max(1, Math.ceil(d*Math.max(Math.abs(k[0]), Math.abs(k[0] + k[1]*d))/.1)), h = d/n;
    const turn = (s: number) => b + k[0]*s + k[1]*s*s/2;
    for (let j = 0; j < n; j++) {
      const [p, q, r] = [turn(j*h), turn((j+.5)*h), turn((j+1)*h)];
      x += h/6*(Math.sin(p) + 4*Math.sin(q) + Math.sin(r));
      y += h/6*(Math.cos(p) + 4*Math.cos(q) + Math.cos(r));
    }
    b = turn(d);
  }
  return { x, y, b };
}

/** Độ nghiêng (%) mặt đường hai phía tại một lý trình, nội suy như máy chủ. Dương là mép ngoài cao hơn tim. */
export function tiltAt(drawing: Drawing, sta: number) {
  const rows = drawing.model.alignment.superelevation;
  if (!rows.length) return;
  const k = rows.findIndex(r => r.sta >= sta), a = rows[k < 0 ? rows.length-1 : Math.max(0,k-1)], b = rows[k < 0 ? rows.length-1 : k];
  const t = b.sta > a.sta ? Math.min(1, Math.max(0, (sta-a.sta)/(b.sta-a.sta))) : 0;
  return { left: a.left_pct+(b.left_pct-a.left_pct)*t, right: a.right_pct+(b.right_pct-a.right_pct)*t };
}

const bandNames: Record<string,string> = {lan_xe:"Làn xe",lan_dung_khan_cap:"Làn dừng",dai_phan_cach:"Phân cách",
  vuot_noi_lan:"Vuốt nối",vuot_noi_le:"Vuốt nối",vuot_noi_phan_cach:"Vuốt nối"};

export function widthsAt(drawing: Drawing, sta: number, from?: Section) {
  const list = drawing.model.typical_sections as Section[];
  const sec = from ?? list.find(s => s.sta_from <= sta && sta <= s.sta_to);
  if (!sec?.elements.length) return;
  const t = sec.sta_to > sec.sta_from ? (sta-sec.sta_from)/(sec.sta_to-sec.sta_from) : 0;
  // Trong đoạn vuốt nối bề rộng đổi đều; dải đang bằng 0 thì chưa có gì để vẽ.
  const parts = sec.elements.filter(e => e.name in bandNames).map(e => ({ ...e, width: e.width+((e.width_end ?? e.width)-e.width)*t }))
    .filter(e => e.width > 0 || !e.name.startsWith("vuot_noi"));
  if (!parts.length || parts.some(e => e.width <= 0 || e.count === 0)) return;
  const half = (side: string) => parts.reduce((w,e) => w + (e.side === "center" ? .5 :
    e.side === "both" || e.side === side ? 1 : 0) * e.width * (e.count ?? 1), 0);
  return { left: half("left"), right: half("right"), parts };
}

function Dimension({ a, b, y, value }: { a: number; b: number; y: number; value: number }) {
  if (b-a < 1) return null;
  return <g className="dim">
    <path d={`M${a} ${y}H${b} M${a} ${y-9}v20 M${b} ${y-9}v20 M${a-4} ${y+5}l8 -10 M${b-4} ${y+5}l8 -10`}/>
    {b-a>36 && <text x={(a+b)/2} y={y-9} textAnchor="middle">{metres(value,3)} m</text>}
  </g>;
}

const labels = ["A","B"];
const LONG = "Cắt dọc cầu";
const stationLabel = (x: number) => metres(x,2)+" m";
export function CadSheet({ id, drawing, bridge, station, cuts, violations, selected, onSelect, onCut, onPick, onSpan, side, view, setView }: Props) {
  const transverse = side==="forward" || side==="back";
  const [zoom,setZoom] = useState(1);
  const cross = useCrossSection(id, station, bridge, drawing, view==="Mặt cắt" && transverse);
  const [saveError, setSaveError] = useState("");
  const [longSpan, setLongSpan] = useState(0);
  const [offset, setOffset] = useState("0");
  const away = offset.trim() ? Number(offset.replace(",",".")) : NaN;
  const along = view===LONG && !!bridge;
  const long = useLongSection(id, bridge, away, drawing, along);
  const hatch = useId().replace(/:/g, "");
  const { horizontal, vertical } = drawing.model.alignment;
  const [start,end] = limits(drawing);
  const spans = spansOf(bridge);
  const span = spans.find(s=>s.from<=station && s.to>=station);
  const width = widthsAt(drawing,station);
  const ground = bridge?.ground;
  const tilt = tiltAt(drawing,station);
  const signed = (v: number) => (v>0?"+":v<0?"−":"")+metres(Math.abs(v),2)+" %";
  const tiltText = tilt && <text x="845" y="446" textAnchor="end" data-testid="tilt">Siêu cao tại {stationLabel(station)} · Trái {signed(tilt.left)} · Phải {signed(tilt.right)}</text>;
  const showBridge = spans.length>0 && spans[0].from>=start && spans[spans.length-1].to<=end;
  const hasZ = vertical.length>1;
  const z = (s: number) => profileAt(vertical,s).elev;
  const ink = "url(#"+hatch+")";
  function marker(mark:Mark, i:number, x:number, y:number, bearing:number) {
    const rot = (bearing + angle(mark.side))*180/Math.PI;
    const flat=isLevel(mark.side);
    const dy=flat ? -36 : -67;
    return <g className="cut" key={i} onClick={()=>onCut(mark)} transform={`translate(${x} ${y}) rotate(${flat?0:rot})`}>
      <title>{labels[i]} · {stationLabel(mark.station)} · {sides[mark.side]}</title>
      {flat ? <path d="M0 -22V0"/> : <>
        <path d="M0 -53V53"/>
        <path className="cut-cap" d="M0 -53v15 M0 38v15"/>
        <polygon points="0,48 -12,43 -12,53"/>
        <polygon points="0,-48 -12,-53 -12,-43"/>
      </>}
      <circle r="14" cy={dy}/>
      <text y={dy+5} textAnchor="middle" transform={`rotate(${flat?0:-rot} 0 ${dy})`}>{labels[i]}</text>
      {flat && <text y="28" textAnchor="middle" className="cut-letter">{mark.side==="up"?"+Z":"−Z"}</text>}
    </g>;
  }

  function plan() {
    const origin = gridPoint(horizontal,start), last = gridPoint(horizontal,end);
    if (!origin || !last || horizontal.some((l:Line)=>!gridPoint(horizontal,l.sta_start+l.length/2))) {
      const line = drawing.centerline.coordinates;
      if (!line.length) return <text x="55" y="170">Thiếu tim tuyến.</text>;
      const pts = line.map(([x,y])=>[(x-line[0][0])*Math.cos(line[0][1]*Math.PI/180),line[0][1]-y]);
      const box = pts.reduce(([l,r,t,b],[x,y])=>[Math.min(l,x),Math.max(r,x),Math.min(t,y),Math.max(b,y)],[0,0,0,0]);
      const k = Math.min(760/(box[1]-box[0]||1),260/(box[3]-box[2]||1));
      return <><polyline className="bold" points={pts.map(([x,y])=>[70+(x-box[0])*k,120+(y-box[2])*k].join(",")).join(" ")}/>
        <text x="54" y="430">Tim lấy mẫu theo bản đồ · Chưa có đường chiếu chính xác cho đường cong.</text></>;
    }
    const theta = Math.atan2(last.x-origin.x,last.y-origin.y);
    const xy = (s: number, offset=0) => {
      const p = gridPoint(horizontal,s)!;
      const dx = p.x-origin.x + offset*Math.cos(p.b), dy = p.y-origin.y - offset*Math.sin(p.b);
      return [dx*Math.sin(theta)+dy*Math.cos(theta), dx*Math.cos(theta)-dy*Math.sin(theta)];
    };
    const steps = [...horizontal.flatMap((l:Line)=>Array.from({length:l.type==="line"?1:24},
      (_,i,n=l.type==="line"?1:24)=>l.sta_start+l.length*i/n)),end];
    const nodes = steps.map(s=>xy(s));
    const xs = nodes.map(p=>p[0]), ys = nodes.map(p=>p[1]);
    const l=Math.min(...xs), r=Math.max(...xs), top=Math.min(...ys), bottom=Math.max(...ys);
    const routeWidth = Math.max(0,...steps.map(s=>{
      const w=widthsAt(drawing,s);
      return w?Math.max(w.left,w.right):0;
    }));
    const k = Math.min(750/Math.max(1,r-l+2*routeWidth),190/Math.max(1,bottom-top+2*routeWidth));
    const pt = (s:number,w=0) => {
      const [x,y]=xy(s,w);
      return [450+(x-(l+r)/2)*k,240+(y-(top+bottom)/2)*k];
    };
    const trace = (a:number,b:number,w=0) => [a,...steps.filter(s=>s>a && s<b),b].map(s=>pt(s,w).join(",")).join(" ");
    const typical = drawing.model.typical_sections as Section[];
    return <>
      <text x="54" y="102">Tim lưới chiếu · Xoay theo dây cung đầu – cuối</text>
      <g transform={`translate(812 107) rotate(${90-theta*180/Math.PI})`}><path className="bold" d="M0 24V-20L-6 -8H6L0 -20"/><text x="-5" y="-28">B</text></g>
      {typical.map((sec,i)=>{
        const a=Math.max(start,sec.sta_from), b=Math.min(end,sec.sta_to), w=widthsAt(drawing,(a+b)/2);
        if (!w || a>=b) return null;
        const taper = sec.elements.some(e=>e.width_end!=null);
        const edge = (side:"left"|"right", sign:number) => taper
          ? [a,...steps.filter(s=>s>a && s<b),b].map(s=>pt(s,sign*(widthsAt(drawing,s,sec)?.[side]??w[side])).join(",")).join(" ")
          : trace(a,b,sign*w[side]);
        return <g key={i}>
          <polyline className="bold" points={edge("left",-1)}/>
          <polyline className="bold" points={edge("right",1)}/>
        </g>;
      })}
      {showBridge && spans.map((s,i)=>{
        const w=widthsAt(drawing,(s.from+s.to)/2);
        if (!w || s.from<start || s.to>end) return null;
        // Chỗ đổi mặt cắt có hai điểm sát nhau, để bề rộng nhảy bậc đúng chỗ và không mất đoạn mở rộng nằm lọt trong nhịp.
        const edges = typical.flatMap(sec=>[sec.sta_from,sec.sta_to]).filter(v=>v>s.from&&v<s.to);
        const marks = [...new Set([s.from+1e-3,...steps.filter(v=>v>s.from&&v<s.to),...edges.flatMap(v=>[v,v+1e-3]),s.to])].sort((a,b)=>a-b);
        const at = (v:number) => widthsAt(drawing,v) ?? w;
        const border = [...marks.map(v=>pt(v,-at(v).left)),...marks.reverse().map(v=>pt(v,at(v).right))];
        const pier=bridge?.declaration?.pier;
        const here=at(s.from+1e-3), middle=(here.right-here.left)/2;
        return <g key={i} onClick={()=>{onPick(bridge!.id);onSpan(i);}}>
          <polygon points={border.map(p=>p.join(",")).join(" ")} className={s===span?"span active":"span"}/>
          {i>0 && pier?.along && pier.across && s.from-pier.along/2>=start && s.from+pier.along/2<=end && <polygon className="hidden-edge" points={[-1,1].flatMap(d=>
            [-d,d].map(side=>pt(s.from+d*pier.along!/2,middle+side*pier.across!/2).join(","))).join(" ")}/>}
        </g>;
      })}
      <polyline className="axis" points={trace(start,end)}/>
      {violations.map(v=>v.sta_from>=start && v.sta_from<=end && <circle key={v.id} className="issue" r={selected===v.id?10:6}
        cx={pt(v.sta_from)[0]} cy={pt(v.sta_from)[1]} onClick={()=>onSelect(v.id)}><title>{v.id} · {v.title}</title></circle>)}
      {cuts.map((m,i)=>{
        const p=gridPoint(horizontal,m.station);
        if(!p) return null;
        const [x,y]=pt(m.station);
        return marker(m,i,x,y,p.b-theta);
      })}
      <circle className="cursor" r="6" cx={pt(station)[0]} cy={pt(station)[1]}/>
      <text x="65" y="354">{stationLabel(start)}</text><text x="835" y="354" textAnchor="end">{stationLabel(end)}</text>
      <text x="55" y="402">Dài theo tim · {stationLabel(end-start)}</text>
      {showBridge && <text x="55" y="432">{bridge?.id} · {spans.length} nhịp · {stationLabel(spans[spans.length-1].to-spans[0].from)} · Chọn nhịp để xem mặt cắt</text>}
      {tiltText}
    </>;
  }
  function profile() {
    if (!hasZ) return <text x="55" y="160">Thiếu dữ liệu trắc dọc.</text>;
    const a=vertical[0].sta,b=vertical[vertical.length-1].sta;
    if (b<=a) return <text x="55" y="160">Thiếu phạm vi cao độ.</text>;
    const sample=Array.from({length:401},(_,i)=>a+(b-a)*i/400);
    const values=sample.map(z);
    const endBlock = bridge?.declaration?.abutment?.length;
    const support = (sta:number, along?:number|null, depth?:number|null) => {
      if (ground===undefined || !along || !depth || sta<a || sta>b) return null;
      const top=y(z(sta)-depth);
      return <rect className="support" x={x(sta-along/2)} width={x(sta+along/2)-x(sta-along/2)}
        y={top} height={Math.max(0,y(ground)-top)} fill={ink} stroke="#172e46"/>;
    };
    const lo=Math.min(...values,bridge?.ground ?? Infinity,...spans.map(s=>z(s.from)-(s.deck_depth??0)));
    const hi=Math.max(...values), scale=185/Math.max(1,hi-lo);
    const x=(s:number)=>76+(s-a)*748/(b-a), y=(v:number)=>334-(v-lo)*scale;
    const curve=(from:number,to:number,d=0)=>[from,...sample.filter(s=>s>from&&s<to),to].map(s=>[x(s),y(z(s)-d)]);
    return <>
      <text x="55" y="97">Cao độ (m) · Phóng đứng ×{metres(scale*(b-a)/748,2)}</text>
      {[lo,hi].map((h,i)=><g key={i}><path className="guide" d={`M72 ${y(h)}H837`}/><text x="32" y={y(h)-4}>{metres(h,2)}</text></g>)}
      {bridge?.ground!==undefined && <path className="hidden-edge" d={`M72 ${y(bridge.ground)}H837`}/>}
      {showBridge && spans.map((s,i)=>{
        const pier=bridge?.declaration?.pier, depth=s.deck_depth;
        const left=x(s.from),right=x(s.to);
        return <g key={i} onClick={()=>{onPick(bridge!.id);onSpan(i);}}>
          {depth!==null && <polygon className={s===span?"span active":"span"} points={[...curve(s.from,s.to),...curve(s.from,s.to,depth).reverse()].map(p=>p.join(",")).join(" ")}/>}
          {i===0 ? support(s.from,endBlock,depth) :
            support(s.from,pier?.along,Math.max(depth??0,spans[i-1].deck_depth??0))}
          {i===spans.length-1 && support(s.to,endBlock,depth)}
          <path className="witness" d={`M${left} ${y(z(s.from))}V380 M${right} ${y(z(s.to))}V380`}/>
          <Dimension a={left} b={right} y={383} value={s.length!}/>
        </g>;
      })}
      {cuts.map(({station:s,side:d},i)=>s>=a && s<=b &&
        <g className="cut" key={i} transform={`translate(${x(s)} 0)`} onClick={()=>onCut(cuts[i])}>
          <title>{labels[i]} · {stationLabel(s)} · {sides[d]}</title>
          <path d="M0 131V354"/>
          <circle cy="117" r="14"/>
          <text y="122" textAnchor="middle">{labels[i]}</text>
          {d==="back" || d==="forward" ?
            <polygon transform={d==="back"?"scale(-1 1)":undefined} points="0,350 -11,345 -11,355"/> :
            <text className="cut-letter" y="363" textAnchor="middle">
              {{up:"+Z",down:"−Z",left:"T",right:"P"}[d]}
            </text>}
        </g>)}
      <polyline className="bold" points={curve(a,b).map(p=>p.join(",")).join(" ")}/>
      <path className="axis" d={`M${x(station)} 146V365`}/>
      {station>=a && station<=b && <circle className="cursor" cx={x(station)} cy={y(z(station))} r="6"/>}
      <text x="55" y="426">Trắc dọc thiết kế · Kết cấu sơ bộ theo khai báo{bridge?.ground!==undefined?" · Nền giả định "+stationLabel(bridge.ground):""}</text>
      {tiltText}
    </>;
  }

  function section() {
    if (transverse) return cross.data ? <CrossSectionDrawing data={cross.data} reverse={side==="back"} fill={ink}/> :
      <text x="55" y="162">{cross.error ? "Chưa vẽ được: "+cross.error : "Đang tính mặt cắt…"}</text>;
    if (!width) return <text x="55" y="162">Thiếu bề rộng mặt cắt tại đây.</text>;
    const total=width.left+width.right;
    if (!(total>0)) return <text x="55" y="162">Thiếu kích thước hợp lệ.</text>;
    const k=700/total, c=100+k*width.left;
    const depth=span?.deck_depth;
    const height=depth ? k*depth : 0;
    const pieces = (side: string) => width.parts.filter(e=>e.side===side || (side!=="center" && e.side==="both"))
      .flatMap(e=>Array.from({length:e.count??1},()=>e));
    const bands = [...pieces("left").reverse(),...pieces("center"),...pieces("right")];
    let u=100;
    return <>
      <text x="50" y="100">THAM CHIẾU NGANG · {stationLabel(station)}</text>
      <text x="850" y="100" textAnchor="end">{sides[side]}</text>
      <Dimension a={100} b={800} y={145} value={total}/>
      <Dimension a={100} b={c} y={184} value={width.left}/>
      <Dimension a={c} b={800} y={184} value={width.right}/>
      <path className="guide" d="M100 134V272 M800 134V272"/>
      {bands.map((band,i)=>{
        const a=u, b=u+band.width*k;
        u=b;
        return <g key={i}>
          <Dimension a={a} b={b} y={221} value={band.width}/>
          <path className="witness" d={`M${a} 218V274`}/>
          {b-a>90 && <text x={(a+b)/2} y="251" textAnchor="middle">{bandNames[band.name]}</text>}
        </g>;
      })}
      {depth && height<=110 && <g>
        <path className="hidden-edge" d={`M100 270v${height}h700v-${height}`}/>
        <path className="guide" d={`M800 270h40 M800 ${270+height}h40`}/>
        <path className="measure-depth" d={`M820 270v${height} M816 275l8 -10 M816 ${275+height}l8 -10`}/>
        <text textAnchor="middle" transform={`translate(839 ${270+height/2}) rotate(-90)`}>{metres(depth,3)} m</text>
      </g>}
      <path className="bold" d="M100 270H800"/>
      <path className="axis" d={`M${c} 165V380`}/>
      <text x={c+10} y="296" className="caption">Tim</text>
      {hasZ && station>=vertical[0].sta && station<=vertical[vertical.length-1].sta &&
        <g><path className="level" d={`M${c} 270l24 42h125`}/>
          <text className="level-text" x={c+32} y="335">H = {metres(z(station),3)} m</text></g>}
      <text x="50" y="401" className="caption">{span ? span.girder_type+" · "+(depth?"Chiều cao "+stationLabel(depth):"Thiếu chiều cao"):"Mặt đường theo mặt cắt điển hình"}</text>
      <text x="50" y="430">Thiếu biên tiết diện thực · Không suy ra khoang rỗng, cốt thép, dốc ngang hay khối lượng.</text>
    </>;
  }

  const cut=cuts.findIndex(m=>m.station===station && m.side===side);
  return <div className="cad">
    <div className="vis-tools">
      {["Bình đồ","Trắc dọc","Mặt cắt",...(bridge ? [LONG] : [])].map(t=><button key={t} aria-pressed={view===t} onClick={()=>setView(t)}>{t}</button>)}
      <button onClick={()=>setZoom(zoom===1?1.75:1)}>{zoom===1?"Phóng to":"Vừa tờ"}</button>
      {view==="Mặt cắt" && cross.data && <button onClick={()=>{setSaveError("");
        downloadSection(id,station,bridge).catch(e=>setSaveError("Chưa tải được: "+(e instanceof Error?e.message:e)));}}>Tải DXF</button>}
      {along && <>
        <select aria-label="Đoạn cầu cần xem" value={long.data?.spans.some(s=>s.index===longSpan) ? longSpan : 0} onChange={e=>setLongSpan(Number(e.target.value))}>
          <option value={0}>Cả cầu</option>
          {long.data?.spans.map(s=><option key={s.index} value={s.index}>Nhịp {s.index}</option>)}
        </select>
        <label>Cách tim (m, phải là dương) <input aria-label="Cách tim" inputMode="text" size={5} value={offset} onChange={e=>setOffset(e.target.value)}/></label>
        {long.data && <button onClick={()=>{setSaveError("");
          downloadLongSection(id,bridge!,away).catch(e=>setSaveError("Chưa tải được: "+(e instanceof Error?e.message:e)));}}>Tải DXF</button>}
      </>}
    </div>
    <div className={zoom===1?"paper fit-sheet":"paper"}>
      <svg viewBox="0 0 900 540" data-sheet={view} role="img" aria-label={view} style={{width:zoom*100+"%"}}>
        <defs>
          <pattern id={hatch} width="7" height="7" patternUnits="userSpaceOnUse">
            <path d="M0 7L7 0" stroke="#748995" strokeWidth="1"/>
          </pattern>
        </defs>
        <rect x="15" y="15" width="870" height="510" fill="white" stroke="#112938" strokeWidth="2"/>
        <path className="guide" d="M15 71H885 M15 459H885 M505 459V525 M718 459V525"/>
        <text className="title" x="44" y="52">{view==="Mặt cắt" && !transverse?"SƠ ĐỒ NGANG":view.toUpperCase()} {view==="Mặt cắt" && transverse && cut>=0 && labels[cut]+"–"+labels[cut]}</text>
        <text x="852" y="50" textAnchor="end">LÝ TRÌNH  /  {stationLabel(station)}</text>
        {end<=start ? <text x="54" y="140">Thiếu phạm vi lý trình.</text> :
         view==="Bình đồ"?plan():view==="Trắc dọc"?profile():along?(long.data ?
           <LongSectionDrawing data={long.data} span={longSpan} station={station} fill={ink}/> :
           <text x="55" y="162">{long.error ? "Chưa vẽ được: "+long.error : "Đang tính mặt cắt…"}</text>):section()}
        <text x="40" y="485" className="caption">{bridge?.id ?? "Tuyến"} · {drawing.model.source.file?.slice(0,32) ?? "Chưa rõ tệp"}</text>
        <text x="40" y="508">Xem trước · Không đo từ hình hiển thị</text>
        <text x="525" y="485">ĐƠN VỊ</text><text x="525" y="509" className="caption">mét (m)</text>
        <text x="735" y="485">PHIÊN BẢN</text><text x="735" y="509" className="caption">Chưa có mã</text>
      </svg>
    </div>
    <div className="cad-note">
      <span>{view==="Mặt cắt" && width ? "Rộng "+stationLabel(width.left+width.right) :
        "Dài theo tim "+stationLabel(end-start)}</span>
      {view==="Mặt cắt" && width && <span>Trái {stationLabel(width.left)} · Phải {stationLabel(width.right)}</span>}
      {span && <span>Nhịp {spans.indexOf(span)+1} · {stationLabel(span.to-span.from)} · {span.girder_type}</span>}
    </div>
    {view==="Mặt cắt" && <small className="section-status">{!transverse ?
      "Chỉ có sơ đồ bề rộng ngang tại cọc. Chưa có biên cắt theo hướng này. Không dùng để đo." : cross.data ?
      ["Tính từ mô hình, không phải từ hình 3D.", ...cross.data.warnings].join(" ") : ""}{saveError && " "+saveError}</small>}
    {along && <small className="section-status">{long.data ? ["Tính từ mô hình, không phải từ hình 3D. Nét đứt là phần nhìn thấy phía sau.",
      ...(long.data.ground_m===null ? [] : ["Khoảng trống dưới dầm đo tới nền phẳng giả định, không phải tĩnh không theo quy chuẩn."]),
      ...long.data.warnings].join(" ") : ""}{saveError && " "+saveError}</small>}
  </div>;
}
