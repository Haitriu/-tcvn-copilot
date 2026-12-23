// DETAIL=1 E2E_GROUP=workspace bash e2e/run.sh. BASELINE=1 đo giao diện PR #97.
const assert = require('node:assert/strict');

// Riêng mẫu C1. Đọc POSITION của mặt cầu do trimesh xuất, tách khỏi GLB thân đường.
// Chỉ áp dụng khi các đỉnh đã ở hệ lưới của dự án và không có biến đổi nút.
async function deckOf(response) {
  const bytes = await response.body();
  assert.equal(bytes.toString('ascii',0,4),'glTF');
  assert.equal(bytes.readUInt32LE(4),2);
  const end = 20+bytes.readUInt32LE(12);
  const gltf = JSON.parse(bytes.toString('utf8',20,end));
  for(const node of gltf.nodes) {
    assert.ok(!node.translation && !node.rotation && !node.scale);
    if(node.matrix) assert.deepEqual(node.matrix,[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]);
  }
  const mesh = gltf.meshes.find(m=>m.name==='deck');
  assert.ok(mesh);
  const vertices = mesh.primitives.flatMap(p=>{
    const a = gltf.accessors[p.attributes.POSITION], v = gltf.bufferViews[a.bufferView];
    assert.ok(a.componentType===5126 && a.type==='VEC3' && !a.sparse && v.buffer===0);
    const offset=end+8+(v.byteOffset??0)+(a.byteOffset??0);
    return Array.from({length:a.count},(_,i)=>[0,4,8].map(k=>bytes.readFloatLE(offset+i*(v.byteStride??12)+k)));
  });
  const headers = response.headers();
  const origin=['origin-lon','origin-lat','origin-height','grid-convergence'].map(key=>Number(headers['x-'+key]));
  assert.ok(origin.every(Number.isFinite) && vertices.length);
  return {origin,vertices};
}

module.exports = async function detail({page,viewer,center,shot,bridgeResponse,baseline}) {
  const line = JSON.parse(bridgeResponse.headers()['x-bridge-line']);
  assert.ok(line.length>=2);
  const deck=await deckOf(bridgeResponse);
  const button = name => viewer.getByRole('button',{name,exact:true});
  const click = name => button(name).click({timeout:60000});
  const size = async width=>{
    await page.setViewportSize({width,height:width===390?844:900});
    await center();
    await page.waitForTimeout(850);
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
  };
  const measure = async name=>{
    await page.waitForTimeout(750);
    const result=await page.evaluate(({line,deck})=>{
      const C=window.cesiumMetrics, scene=window.view, canvas=scene.canvas;
      const pts=line.map(p=>C.SceneTransforms.worldToWindowCoordinates(scene,C.Cartesian3.fromDegrees(...p)));
      const xs=pts.map(p=>p.x), ys=pts.map(p=>p.y);
      const w=canvas.clientWidth,h=canvas.clientHeight;
      const [lon,lat,height,convergence]=deck.origin;
      const matrix=C.Transforms.headingPitchRollToFixedFrame(C.Cartesian3.fromDegrees(lon,lat,height),
        new C.HeadingPitchRoll(C.Math.toRadians(convergence),0,0));
      const inside=deck.vertices.filter(v=>{
        const world=C.Matrix4.multiplyByPoint(matrix,C.Cartesian3.fromArray(v),new C.Cartesian3());
        const p=C.SceneTransforms.worldToWindowCoordinates(scene,world);
        return p && p.x>0 && p.x<w && p.y>0 && p.y<h;
      }).length;
      return {w,h,inside,vertices:deck.vertices.length,spanFraction:(Math.max(...xs)-Math.min(...xs))/w,range:[Math.min(...xs),Math.max(...xs)],
        visible:xs.every(x=>x>0&&x<w)&&ys.every(y=>y>0&&y<h),
        orthoWidth:scene.camera.frustum.width, heading:scene.camera.heading,pitch:scene.camera.pitch,eye:C.Cartesian3.pack(scene.camera.positionWC,[])};
    },{line,deck});
    console.log(name, JSON.stringify(result));
    await shot(name);
    return result;
  };
  await page.waitForFunction(()=>window.view?.globe.tilesLoaded,null,{timeout:90000});
  // Chỉ dùng để so ảnh hai phiên bản cùng hướng và cùng số pixel CSS mỗi mét.
  if(process.env.MATCH) {
    await click('3D kỹ thuật');
    for(const w of [1440,390]) {
      await size(w);
      await click('Vừa cầu');
      await viewer.getByLabel('Hướng nhìn').selectOption({label:'Trước'});
      await page.waitForFunction(()=>window.view.camera.frustum.width>0 && Math.abs(window.view.camera.pitch)<.001);
      await page.waitForTimeout(1000);
      const scale=w===390?1.8:4;
      await page.evaluate(scale=>{
        const scene=window.view;
        const apply=()=>{scene.camera.frustum.width=scene.canvas.clientWidth/scale;};
        window.stopMatch=scene.preUpdate.addEventListener(apply);
        apply();
        scene.requestRender();
      },scale);
      const m=await measure('matched-'+w);
      await page.evaluate(()=>window.stopMatch());
      assert.ok(m.visible && Math.abs(m.pitch)<.001 && Math.abs(Math.sin(m.heading))<.001);
      assert.ok(Math.abs(m.w/m.orthoWidth-scale)<.001);
    }
    return;
  }
  for(const w of [1440,390]){
    await size(w);
    await click('Vừa cầu');
    const m=await measure('fit-'+w);
    if(!baseline) assert.ok(m.visible && m.inside===m.vertices && m.spanFraction>.60,'Không đóng khung được các nhịp cầu');
    await click('3D kỹ thuật');
    await viewer.getByLabel('Hướng nhìn').selectOption({label:'Trước'});
    await measure('front-'+w);
    await click('3D phối cảnh');
  }
  await size(1440);
  await click('2D CAD');
  await click('Trắc dọc');
  await shot('profile');
  await click('Mặt cắt');
  await viewer.getByTestId('exact-section').waitFor();
  await shot('section');
  if(baseline) return;
  assert.match(await viewer.locator('svg[data-sheet]').textContent(),/14 m/);
  await click('3D kỹ thuật');
  await click('Thu bảng');
  assert.ok(await page.locator('.drawing-tools').isHidden());
  await click('Mở bảng');
  assert.ok(await page.locator('.drawing-tools').isVisible());
  await click('Toàn màn hình');
  const spans=viewer.getByLabel('Tập trung nhịp');
  for (const w of [1440,390]) {
    await size(w);
    await click('Vừa cầu');
    const m=await measure('full-'+w);
    assert.ok(m.w>=w-20 && m.visible && m.inside===m.vertices && m.spanFraction>.60);
    await click('Góc 3/4');
    const oblique=await measure('angle-'+w);
    assert.equal(oblique.inside,oblique.vertices);
    await spans.selectOption('2');
    const close=await measure('span-'+w);
    assert.equal(await viewer.locator('.vis-inspector').getAttribute('data-station'),'250');
    assert.ok(close.spanFraction>oblique.spanFraction*1.4);
    await click('Nhìn cạnh');
    const edge=await measure('side-'+w);
    assert.ok(Math.abs(edge.pitch)<.15);
    // Xoay thật dưới gầm nhịp và tắt lớp đường để xem riêng kết cấu GLB.
    const toggle=viewer.locator('.vis-layers summary');
    await toggle.click();
    const road=viewer.getByRole('checkbox',{name:'Thân đường'});
    await road.uncheck();
    await toggle.click();
    const box=await viewer.locator('canvas').first().boundingBox();
    const x=box.x+box.width/2,y=box.y+box.height/2;
    await page.mouse.move(x,y);
    await page.mouse.down();
    await page.mouse.move(x-63,y+45,{steps:5});
    await page.mouse.up();
    const under=await measure('under-'+w);
    assert.ok(under.pitch>.2);
    await toggle.click();
    await road.check();
    await toggle.click();
    await click('2D CAD');
    await click('Trắc dọc');
    await shot('profile-full-'+w);
    await click('Mặt cắt');
    await shot('section-full-'+w);
    await click('3D kỹ thuật');
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
  }
  await page.keyboard.press('Escape');
  await button('Toàn màn hình').waitFor();
  assert.ok(await page.locator('.drawing-tools').isVisible());
  console.log('PASS VIS-06 · tập trung cầu, nhịp, góc, CAD và khôi phục bảng');
};
