import {useState} from "react";
import {get} from "../api";
import catalog from "./catalog.json";

export function sourceFor(doc:string){
  const code=doc?.includes("117:2024")?"57/2024/TT-BGTVT":doc;
  return catalog.find(x=>x.code===code)?.url;
}
export function Library(){
  const [q,setQ]=useState("");
  const [matches,setMatches]=useState<{source:string;page:number;excerpt:string}[]>([]);
  const [status,setStatus]=useState("");
  const [busy,setBusy]=useState(false);
  async function search(){
    setBusy(true);setStatus("");setMatches([]);
    try{
      const items=await get<typeof matches>("/drawing/references?q="+encodeURIComponent(q));
      setMatches(items);setStatus(items.length?"Đoạn trích chưa xác minh · tối đa 20 kết quả":"Chưa tìm thấy trong những trang đã nhập và đọc được.");
    }catch{setStatus("Không tra cứu được kho đã nhập.");}
    finally{setBusy(false);}
  }
  const list=catalog.filter(x=>[x.code,x.title,x.topic].join(" ").toLocaleLowerCase().includes(q.toLocaleLowerCase().trim()));
  return <details className="card drawing-library">
    <summary>Tra cứu văn bản và tài liệu thiết kế · {catalog.length} nguồn</summary>
    <p>Liên kết tới Cổng Chính phủ và VSQI. Hãy đối chiếu bản gốc, sửa đổi và hiệu lực theo ngày của dự án. Tìm theo trang chỉ áp dụng cho PDF đã nhập có lớp chữ.</p>
    <input disabled={busy} maxLength={120} type="search" value={q} placeholder="Tìm cầu vượt, cao tốc, số hiệu…" onChange={e=>{setQ(e.target.value);setStatus("");setMatches([]);}}/>
    <button className="s" disabled={busy||q.trim().length<3} onClick={search}>Tìm trong PDF đã nhập</button>
    <p>{status}</p>
    <div>{matches.map((m,i)=><a key={i} href={m.source+"#page="+m.page} target="_blank" rel="noreferrer"><b>{m.source.split("/").pop()} · trang {m.page}</b> …{m.excerpt}…</a>)}</div>
    <div>{list.map(x=><a key={x.code} href={x.url} target="_blank" rel="noreferrer"><strong>{x.code}</strong> · {x.title} <small>{x.topic}</small></a>)}
      {!list.length&&<p>Chưa có nguồn phù hợp.</p>}</div>
  </details>;
}
