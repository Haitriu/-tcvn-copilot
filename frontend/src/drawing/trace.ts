export type XY = [number, number];

// Dò nét tối giữa hai điểm chỉ định. Hàng đợi ưu tiên lưu [chi phí, chỉ số pixel].
export function traceInk(rgba: Uint8ClampedArray, width: number, height: number, a: XY, b: XY): XY[] {
  const size = width * height;
  const source = a[1]*width+a[0], target = b[1]*width+b[0];
  if (Math.hypot(a[0]-b[0],a[1]-b[1])<12) throw Error("Chọn hai đầu nét cách nhau ít nhất 12 pixel.");
  const costs = new Float64Array(size).fill(Infinity);
  const parents = new Int32Array(size).fill(-1);
  const ink = new Float32Array(size);
  for(let i=0;i<size;i++){
    const p=i*4;
    ink[i]=(255-Math.min(rgba[p],rgba[p+1],rgba[p+2]))*rgba[p+3]/65025;
  }
  costs[source]=0;
  const heap: XY[] = [[0,source]];
  while(heap.length) {
    const [cost,k]=heap[0], tail=heap.pop()!;
    if(heap.length){
      let i=0;
      while (2*i+1<heap.length) {
        let child=2*i+1;
        if(child+1<heap.length && heap[child+1][0]<heap[child][0]) child++;
        if(heap[child][0]>=tail[0]) break;
        heap[i]=heap[child]; i=child;
      }
      heap[i]=tail;
    }
    if(k===target) break;
    if(cost>costs[k]) continue;
    const x=k%width,y=Math.floor(k/width);
    for(let dy=-1;dy<=1;dy++) for(let dx=-1;dx<=1;dx++){
      if(x+dx<0||x+dx>=width||y+dy<0||y+dy>=height||(!dx&&!dy)) continue;
      const j=k+dy*width+dx;
      const next=cost+(dx&&dy?Math.SQRT2:1)*(1+24*(1-ink[j])**3);
      if(next>=costs[j]) continue;
      costs[j]=next; parents[j]=k;
      let i=heap.length;
      while(i>0 && heap[(i-1)>>1][0]>next){
        heap[i]=heap[(i-1)>>1];i=(i-1)>>1;
      }
      heap[i]=[next,j];
    }
  }
  const path:XY[]=[];
  let dark=0;
  for(let k=target;k>=0;k=parents[k]){
    path.push([k%width,Math.floor(k/width)]);
    if(ink[k]>.4) dark++;
  }
  if(dark<path.length*.75) throw Error("Nét quá mờ hoặc đứt đoạn. Chọn lại hai đầu hoặc vẽ trên bản đồ.");
  path.reverse();
  function simplify(lo:number,hi:number,eps:number):XY[]{
    const [x,y]=path[lo], dx=path[hi][0]-x, dy=path[hi][1]-y;
    let far=eps,pivot=-1;
    for(let i=lo+1;i<hi;i++){
      const u=path[i][0]-x,v=path[i][1]-y;
      const t=Math.min(1,Math.max(0,(u*dx+v*dy)/(dx*dx+dy*dy)));
      const d=Math.hypot(u-t*dx,v-t*dy);
      if(d>far){far=d;pivot=i;}
    }
    return pivot<0?[path[lo]]:[...simplify(lo,pivot,eps),...simplify(pivot,hi,eps)];
  }
  let eps=1.5, points:XY[];
  do {points=[...simplify(0,path.length-1,eps),b];eps*=1.5;} while(points.length>120);
  return points;
}

// Đồng dạng cục bộ, trục Y ảnh hướng xuống. Không sửa méo phối cảnh.
export function locate(path:XY[], start:XY, end:XY):XY[]{
  const [x,y]=path[0], [u,v]=path[path.length-1];
  const a=u-x,b=y-v,n=a*a+b*b;
  const scale=Math.cos((start[1]+end[1])*Math.PI/360);
  const east=(end[0]-start[0])*scale,north=end[1]-start[1];
  const c=(a*east+b*north)/n, s=(a*north-b*east)/n;
  return path.map(([i,j])=>[start[0]+((i-x)*c-(y-j)*s)/scale,start[1]+(i-x)*s+(y-j)*c]);
}
