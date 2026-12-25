const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ hasTouch: true, viewport: out ? { width: 1440, height: 900 } : { width: 1180, height: 700 }, serviceWorkers: 'block', acceptDownloads: true });
  const unexpected = [], errors = [];
  let bridgeResponse;
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, async route => {
    const host = new URL(route.request().url()).origin;
    // Giữ chính xác GLB của lượt mở mẫu. DevTools có thể bỏ body khi app đã đọc Blob.
    if (process.env.DETAIL && host === origin && new URL(route.request().url()).pathname.endsWith('/bridge.glb')) {
      const response = await route.fetch({maxRedirects:0});
      if (response.ok()) bridgeResponse = response;
      return route.fulfill({response});
    }
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({ contentType: 'image/png', body: tile, headers: { 'Access-Control-Allow-Origin': '*' } });
    unexpected.push(host);
    return route.abort();
  });
  const shot = async name => {
    if (!out) return;
    fs.mkdirSync(out, { recursive: true });
    await page.waitForTimeout(800);
    await page.screenshot({ timeout:90000, path: path.join(out, name + '.png') });
  };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();

    const baseline = !!process.env.BASELINE;
    await page.getByTestId("sample-flyover").waitFor();
    if (process.env.NO_GL) {
      await page.evaluate(()=>{
        const real = HTMLCanvasElement.prototype.getContext;
        HTMLCanvasElement.prototype.getContext=function(kind,...args){
          return kind.includes('webgl')? null : real.call(this,kind,...args);
        };
      });
      await page.getByTestId('sample-flyover').click();
      const viewer = page.getByTestId('drawing-viewer');
      await viewer.locator('svg .span').first().waitFor({timeout:60000});
      assert.equal(await viewer.locator('canvas').count(),0);
      assert.equal(await viewer.locator('svg .span').count(),5);
      assert.ok(await viewer.getByRole('button',{name:'3D kỹ thuật'}).isDisabled());
      if (process.env.SECTIONS) await require("./sections.cjs")({page,viewer,shot,webgl:false});
      for(const name of ['Bình đồ','Trắc dọc','Mặt cắt','Cắt dọc cầu']) {
        await viewer.getByRole('button',{name,exact:true}).click();
        for(const width of [1440,768,390]) {
          await page.setViewportSize({width,height:900});
          await viewer.evaluate(el=>el.scrollIntoView({block:'center'}));
          await shot(name+'-'+width);
          assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
        }
      }
      // Cắt dọc lấy từ máy chủ: xem từng nhịp, dời khỏi tim, báo khi ra ngoài mặt cầu, tải DXF. Đang ở khổ 390.
      const long=viewer.getByTestId('long-section'), pick=viewer.getByLabel('Đoạn cầu cần xem'), away=viewer.getByLabel('Cách tim',{exact:true});
      assert.equal(await long.locator('.span').count(),5);
      assert.ok(await long.locator('[data-kind=pier]').count()>=4);
      await pick.selectOption({label:'Nhịp 3'});
      await long.getByText(/^Nhịp 3 · Lý trình/).waitFor();
      await shot('cat-doc-nhip-3');
      for(const tool of [pick,away]) assert.ok((await tool.boundingBox()).height>=44);
      await away.fill('2,5');
      await long.getByText('Cách tim 2,5 m bên phải',{exact:false}).waitFor();
      await away.fill('99');
      await viewer.getByText(/nằm ngoài mặt cầu/).waitFor();
      await away.fill('0');
      await long.getByText('Cắt tại tim',{exact:false}).waitFor();
      const [saved]=await Promise.all([page.waitForEvent('download'),viewer.getByRole('button',{name:'Tải DXF',exact:true}).click()]);
      assert.equal(saved.suggestedFilename(),'cat-doc-cau.dxf');
      assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      console.log('PASS CAD 2D không WebGL · 5 nhịp · 4 tờ × 3 màn hình · cắt dọc cầu');
      return;
    }
    // Đo trong trình duyệt, không gắn biến thử nghiệm vào sản phẩm.
    await page.evaluate(async () => {
      const url = performance.getEntriesByType('resource').find(e => new URL(e.name).pathname.endsWith('/deps/cesium.js'))?.name;
      const C = window.Cesium ?? await import(url);
      if (C) window.cesiumMetrics=C;
      if (C.DataSourceDisplay) {
        window.modelType=C.Model;
        const update=C.DataSourceDisplay.prototype.update;
        C.DataSourceDisplay.prototype.update=function(...args) {
          window.entities=this.defaultDataSource.entities;
          return update.apply(this,args);
        };
      }
      const original = C.Scene.prototype.render;
      C.Scene.prototype.render = function (...args) {
        if (this.canvas.closest('[data-testid=drawing-viewer]') && window.view !== this) {
          window.view=this;
          window.framesSeen=[];window.samplesSeen=[];
          this.postRender.addEventListener(()=>{window.framesSeen.push(performance.now());window.samplesSeen.push(this.msaaSamples);});
        }
        return original.apply(this,args);
      };
    });
    const start = Date.now();
    await page.getByTestId('sample-flyover').click();
    await page.getByText('Đã hiển thị cầu 3D.', {exact:true}).waitFor({timeout:60000});
    console.log({openMs:Date.now()-start});
    const viewer = page.getByTestId('drawing-viewer');
    const canvas = viewer.locator('canvas').first();
    const center = async () => viewer.evaluate(el => el.scrollIntoView({block:'center'}));
    await center();
    if (process.env.SECTIONS) {
      await require("./sections.cjs")({page,viewer,shot,webgl:true});
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      return;
    }
    if (process.env.DETAIL) {
      await require("./detail.cjs")({page,viewer,center,shot,bridgeResponse,baseline});
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      return;
    }
    if (process.env.WIRE_ONLY) {
      await page.setViewportSize({width:1050,height:760});
      await center();
      await viewer.getByRole("button",{name:"3D kỹ thuật",exact:true}).click({timeout:90000});
      await page.waitForFunction(()=>window.view.camera.frustum.width>0);
      const button=viewer.getByRole("button",{name:"Khung dây",exact:true});
      const frame = () => page.evaluate(()=>({
        renders:window.framesSeen.length,
        mesh:Array.from({length:window.view.primitives.length},(_,i)=>window.view.primitives.get(i))
          .filter(p=>p instanceof window.modelType).map(m=>({wire:m.debugWireframe,show:m.show}))
      }));
      await shot('solid');
      const solid=await canvas.screenshot({timeout:90000});
      const initial=await frame();
      await button.click({timeout:90000});
      await page.waitForFunction(n=>window.framesSeen.length>n,initial.renders);
      const after=await frame();
      console.log({initial,after},after.mesh);
      await shot('mesh');
      const mesh=await canvas.screenshot({timeout:90000});
      assert.equal(after.mesh.filter(m=>m.wire&&m.show).length,2);
      assert.ok(!mesh.equals(solid),'Khung dây phải thay đổi hình vẽ');
      await button.click();
      await shot('solid-again');
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      console.log("PASS kết xuất khung dây");
      return;
    }
    if (process.env.CUBE_ONLY) {
      const cube=viewer.getByRole('group',{name:'Khối định hướng'});
      const rotation=()=>cube.locator('div').evaluate(el=>el.style.transform);
      const face=cube.getByRole('button',{name:'Trước',exact:true});
      await face.waitFor({timeout:30000});
      await page.waitForFunction(()=>window.view?.globe.tilesLoaded,null,{timeout:90000});
      const before=await rotation();
      assert.ok(before.includes('rotateX'));
      await shot('orientation');
      await face.click({timeout:90000});
      await page.waitForFunction(()=>window.view.camera.frustum.width>0);
      const after=await rotation();
      assert.notEqual(before,after);
      assert.equal(await viewer.getByRole('button',{name:'3D kỹ thuật'}).getAttribute('aria-pressed'),'true');
      await shot('front');
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      console.log('PASS khối định hướng',{before,after});
      return;
    }
    const drag = async button => {
      const box = await canvas.boundingBox();
      const x = box.x + box.width*.45, y = box.y + box.height*.45;
      await page.mouse.move(x,y);
      await page.mouse.down({button});
      const start = Date.now();
      await page.mouse.move(x+85,y+40,{steps:12});
      await page.mouse.up({button});
      return Date.now()-start;
    };
    const widths = async prefix => {
      for (const width of [1440,768,390]) {
        await page.setViewportSize({width,height:900});
        await center();
        await shot(prefix+'-'+width);
        const overflow = await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth);
        console.log(prefix,width,{overflow});
        if (!baseline) assert.ok(overflow<=1);
      }
      await page.setViewportSize({width:1440,height:900});
      await center();
    };
    const sample = () => page.evaluate(()=>({
      t:performance.now(), frames:window.framesSeen.length, primitives:window.view.primitives.length,
      heap:performance.memory?.usedJSHeapSize, requests:performance.getEntriesByType('resource').length
    }));
    if (process.env.MATRIX) {
      const counts = async name => {
        await page.waitForFunction(()=>window.view && !window.view.isDestroyed() && window.view.globe.tilesLoaded,null,{timeout:90000});
        await page.waitForTimeout(1200);
        const before = await sample();
        await page.waitForTimeout(2000);
        const after = await sample();
        const stats = await page.evaluate(()=>{
          const view=window.view;
          const gl=view.canvas.getContext('webgl2');
          const ext=gl.getExtension('WEBGL_debug_renderer_info');
          return {models:Array.from({length:view.primitives.length},(_,i)=>view.primitives.get(i)).filter(p=>p instanceof window.modelType).length,
            entities:window.entities?.values.length, gpu:ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL)};
        });
        console.log({name,...after,...stats,idleRenders:after.frames-before.frames,idleMs:after.t-before.t});
      };
      await counts('Cầu 5 nhịp');
      await page.getByRole('button',{name:'Dự án mới'}).click();
      const recent=page.getByRole('button',{name:'Mở kết quả'}).first();
      await recent.waitFor();
      const warm=Date.now();
      await recent.click();
      await page.getByText('Đã hiển thị cầu 3D.',{exact:true}).waitFor({timeout:90000});
      console.log({reopenMs:Date.now()-warm});
      await counts('Mở lại cầu');
      await viewer.getByText('Lớp hiện trạng thử nghiệm',{exact:true}).click();
      await viewer.getByRole('checkbox',{name:'Nhà 3D mẫu'}).check();
      await viewer.getByRole('checkbox',{name:'Metro mẫu'}).check();
      await counts('Cầu + lớp nhà và metro tổng hợp');
      await page.getByRole('button',{name:'Dự án mới'}).click();
      await page.getByTestId('sample-highway').click();
      await page.getByTestId('review-summary').getByText('8 phát hiện',{exact:false}).waitFor({timeout:90000});
      await viewer.getByTestId('mode-toggle').click();
      await page.waitForFunction(()=>window.view?.mode===3,null,{timeout:60000});
      await counts('Cao tốc 5 km · 8 phát hiện');
      assert.deepEqual(errors,[]);
      assert.deepEqual(unexpected,[]);
      return;
    }
    await page.waitForFunction(()=>window.view?.globe.tilesLoaded, null, {timeout:90000});
    await page.waitForTimeout(1800);
    const first=await sample();
    await page.waitForTimeout(2000);
    const last=await sample();
    console.log({first,last,idleRenders:last.frames-first.frames,idleMs:last.t-first.t});
    if (!process.env.BENCH) await widths('bridge');
    const renderer = await canvas.evaluate(el=>{
      const gl=el.getContext('webgl2'), ext=gl.getExtension('WEBGL_debug_renderer_info');
      return ext && gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
    });
    await page.waitForTimeout(800);
    const settled = () => page.waitForFunction(()=>window.view.msaaSamples>1 && window.view.globe.tilesLoaded,null,{timeout:60000});
    await settled();
    await page.evaluate(()=>{window.samplesSeen=[];});
    const initial = await page.evaluate(()=>{window.framesSeen=[];const {x,y,z}=window.view.camera.directionWC;return {forward:[x,y,z]};});
    console.log({renderer,drag12ms:await drag('left')});
    const times = await page.evaluate(()=>window.framesSeen);
    const gaps=times.slice(1).map((v,i)=>v-times[i]).sort((a,b)=>a-b);
    console.log({n:gaps.length,p50ms:gaps[Math.floor(gaps.length*.5)],p95ms:gaps[Math.floor(gaps.length*.95)]});
    await shot('drag');
    if (baseline) return;
    // Đang kéo thì bỏ khử răng cưa cho nhẹ, dừng tay thì khung cuối phải nét như trước.
    await settled();
    await page.waitForFunction(()=>window.samplesSeen.at(-1)>1,null,{timeout:60000});
    const samples = await page.evaluate(()=>window.samplesSeen);
    console.log({samples:samples.join('')});
    assert.ok(samples.filter(n=>n===1).length>=5,'Khi kéo phải tạm bỏ khử răng cưa');
    const mode = async name => { console.log('Mở',name); await viewer.getByRole('button',{name,exact:true}).click({timeout:90000}); };
    const pose = () => page.evaluate(() => {
      const camera = window.view.camera;
      const xyz = ({x,y,z})=>[x,y,z];
      return { eye:xyz(camera.positionWC), forward:xyz(camera.directionWC), width:camera.frustum.width };
    });
    const dist = (a,b) => Math.hypot(...a.map((v,i)=>v-b[i]));
    const rotated = await pose();
    assert.ok(dist(initial.forward,rotated.forward)>.05,'Kéo trái phải xoay camera');
    await drag('right');
    const panned = await pose();
    assert.ok(dist(rotated.eye,panned.eye)>1 && dist(rotated.forward,panned.forward)<.001,'Kéo phải dịch');
    await page.mouse.wheel(0,-350);
    await page.waitForTimeout(450);
    const zoomed = await pose();
    assert.ok(dist(panned.eye,zoomed.eye)>1,'Cuộn thu phóng');
    await mode('3D kỹ thuật');
    await page.waitForTimeout(500);
    const ortho = await pose();
    console.log({zoomed,ortho});
    assert.ok(ortho.width>0 && dist(zoomed.eye,ortho.eye)<.01 && dist(zoomed.forward,ortho.forward)<.001);
    await mode('Vừa cầu');
    await mode('Khung dây');
    await page.waitForFunction(()=>{
      const scene=window.view;
      const meshes=Array.from({length:scene.primitives.length},(_,i)=>scene.primitives.get(i));
      return meshes.filter(m=>m.debugWireframe===true).length===2;
    });
    await shot('wire');
    await mode('Khung dây');
    const centerOfCanvas=await canvas.boundingBox();
    const cx=centerOfCanvas.x+centerOfCanvas.width/2, cy=centerOfCanvas.y+centerOfCanvas.height/2;
    await page.mouse.move(cx,cy);
    await page.mouse.wheel(0,-430);
    await page.waitForTimeout(350);
    const beforeTouch=await pose();
    const cdp=await page.context().newCDPSession(page);
    const touch = (type,...xs) => cdp.send('Input.dispatchTouchEvent',{
      type,touchPoints: xs.map((x,id)=>({id,x:cx+x,y:cy}))
    });
    await touch('touchStart',0);
    await touch('touchMove',42);
    await touch('touchEnd');
    const turned=await pose();
    assert.ok(dist(beforeTouch.forward,turned.forward)>.05);
    await touch('touchStart',-30,30);
    await touch('touchMove',-56,56);
    await touch('touchEnd');
    const pinched=await pose();
    assert.ok(pinched.width<turned.width,'Chụm hai ngón thay đổi độ phóng');
    console.log('PASS cảm ứng Chromium', {widthBefore:turned.width,widthAfter:pinched.width});
    await shot('detail');
    await mode('Vừa cầu');
    const face = viewer.getByLabel('Hướng nhìn');
    const directions=[];
    for(const name of ['Trên','Dưới','Trái','Phải','Sau','Trước']) {
      await face.selectOption({label:name});
      await page.waitForTimeout(250);
      directions.push((await pose()).forward);
    }
    for (let i=0;i<6;i+=2) assert.ok(dist(directions[i],directions[i+1])>1.99);
    await mode('Vừa cầu');
    await mode('3D phối cảnh');

    if(process.env.ORBIT_ONLY) return;
    await mode('2D CAD');
    await viewer.locator('svg[data-sheet]').waitFor();
    await widths('cad');
    await mode('Trắc dọc');
    assert.equal(await viewer.locator('.span').count(),5);
    await viewer.locator('.span').nth(1).click();
    const inspection=viewer.locator('.vis-inspector');
    assert.equal(await inspection.getAttribute('data-station'),'210');
    await viewer.getByRole('button',{name:'Đặt A–A'}).click();
    await shot('profile');
    await mode('Mặt cắt');
    assert.match(await viewer.locator('svg[data-sheet]').textContent(),/A–A/);
    await shot('section');
    await mode('2D trực quan');
    await mode('3D kỹ thuật');
    assert.equal(await inspection.getAttribute('data-station'),'210');
    assert.equal(await inspection.locator('strong').textContent(),'C1');
    await shot('technical');
    await mode('Cắt thử');
    const planes = () => page.evaluate(()=>{
      const primitives=window.view.primitives;
      return Array.from({length:primitives.length},(_,i)=>primitives.get(i).clippingPlanes)
        .filter(c=>c?.enabled).map(c=>c.get(0).distance);
    });
    const firstCut=await planes();
    assert.equal(firstCut.length,2);
    await mode('B–B');
    await page.waitForTimeout(350);
    assert.notDeepEqual(await planes(),firstCut);
    // Khi cắt ở B–B, camera phải rời nhịp 2 và theo nhịp 4 chứa đường cắt.
    const focus=viewer.getByLabel('Tập trung nhịp');
    assert.equal(await focus.inputValue(),'3');
    assert.equal(await inspection.getAttribute('data-station'),'292.5');
    await shot('clip');
    await mode('3D phối cảnh');
    await page.waitForTimeout(300);
    assert.equal((await planes()).length,0);
    console.log('PASS 5 nhịp, chọn C1, lý trình, camera, sáu góc, hai mặt phẳng cắt');
    assert.deepEqual(errors,[]);
    assert.deepEqual(unexpected,[]);
  } finally {
    console.log({errors,unexpected});
    await browser.close();
  }
})().catch(e=>{console.error(e); process.exitCode=1;});
