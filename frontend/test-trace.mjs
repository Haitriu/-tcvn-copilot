import assert from 'node:assert/strict';
import {transformSync} from 'esbuild';
import {readFileSync} from 'node:fs';
const code=transformSync(readFileSync(new URL('./src/drawing/trace.ts',import.meta.url),'utf8'),{loader:'ts'}).code;
const {traceInk,locate}=await import('data:text/javascript;base64,'+Buffer.from(code).toString('base64'));
const w=200, h=100;
const data=new Uint8ClampedArray(w*h*4).fill(255);
assert.throws(()=>traceInk(data,w,h,[10,55],[190,55]),/quá mờ/);
for(let x=10;x<=190;x++){
  const y=55-Math.round(35*Math.sin(Math.PI*(x-10)/180));
  for(let i=-1;i<2;i++){const off=4*((y+i)*w+x);data.fill(0,off,off+3);}
}
const path=traceInk(data,w,h,[10,55],[190,55]);
assert.ok(path.length>3 && path.length<=120);
const coords=locate(path,[105.9,20.6],[105.91,20.6]);
assert.deepEqual(coords[0],[105.9,20.6]);
assert.deepEqual(coords.at(-1),[105.91,20.6]);
assert.ok(Math.max(...coords.map(p=>p[1]))>20.601);
console.log("Đạt kiểm thử dò nét cong, ảnh trống, định vị hai đầu và hướng.");
