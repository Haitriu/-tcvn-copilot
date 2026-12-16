import { useRef, useState } from "react";
import { traceInk, type XY } from "./trace";

export function ImageTrace({onTrace}:{onTrace:(points:XY[])=>void}){
  const canvas=useRef<HTMLCanvasElement>(null);
  const [marks,setMarks]=useState<XY[]>([]);
  const [ready,setReady]=useState(false);
  const [message,setMessage]=useState("");
  const version=useRef(0);
  async function read(file:File){
    const current=++version.current;
    setMarks([]);setReady(false);setMessage("");onTrace([]);
    try {
      if(file.size>16*1024*1024) throw Error("Ảnh tối đa 16 MB.");
      const bitmap=await createImageBitmap(file);
      try{
        if(current!==version.current||!canvas.current)return;
        const el=canvas.current;
        const scale=Math.min(1,900/bitmap.width,650/bitmap.height);
        el.width=Math.max(1,Math.round(scale*bitmap.width));el.height=Math.max(1,Math.round(scale*bitmap.height));
        el.getContext("2d")!.drawImage(bitmap,0,0,el.width,el.height);
        setReady(true);
      }finally{bitmap.close();}
    }catch{setMessage("Không đọc được ảnh. Chọn PNG, JPEG hoặc WebP tối đa 16 MB.");}
  }
  function pick(e:React.MouseEvent<HTMLCanvasElement>){
    const el=e.currentTarget,r=el.getBoundingClientRect();
    const p:XY=[Math.min(el.width-1,Math.floor((e.clientX-r.left)*el.width/r.width)),
      Math.min(el.height-1,Math.floor((e.clientY-r.top)*el.height/r.height))];
    setMessage("");onTrace([]);
    if(marks.length!==1){setMarks([p]);return;}
    try{
      const path=traceInk(el.getContext("2d")!.getImageData(0,0,el.width,el.height).data,el.width,el.height,marks[0],p);
      setMarks(path);onTrace(path);
    }catch(err){setMarks([]);setMessage((err as Error).message);}
  }
  return <div>
    <p>Chọn ảnh chụp thẳng, nền sáng. Bấm đầu rồi cuối nét tim tuyến trên ảnh. Bấm lại để dò nét khác.</p>
    <input type="file" accept="image/jpeg,image/png,image/webp" onChange={e=>{if(e.target.files?.[0])void read(e.target.files[0]);}}/>
    <div className="scan-preview" hidden={!ready}>
      <canvas ref={canvas} onClick={pick}/>
      {ready&&<svg viewBox={`0 0 ${canvas.current!.width} ${canvas.current!.height}`}>
        <polyline points={marks.map(p=>p.join(",")).join(" ")} stroke="#ec3055" strokeWidth="3" fill="none"/>
        {marks.map(([x,y],i)=><circle key={i} cx={x} cy={y} r="4" fill="#ec3055" stroke="white"/>)}
      </svg>}
    </div>
    {message&&<p role="alert" className="msg warning">{message}</p>}
    {marks.length>1&&<p>Đã dò {marks.length} đỉnh. Đặt đúng hai đầu tương ứng trên bản đồ. Kiểm tra hướng, tỷ lệ và nét đỏ trước khi dựng.</p>}
  </div>;
}
