const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({viewport:{width:1440,height:900},serviceWorkers:'block'});
  const unexpected = [], errors = [];
  // Read the actual browser response stream. DevTools response.body() can
  // replay a no-store binary request after the browser has consumed it.
  await page.addInitScript(() => {
    const fetchOriginal = window.fetch.bind(window);
    window.fetch = async (...args) => {
      const response = await fetchOriginal(...args);
      if (response.ok && new URL(response.url).pathname.endsWith('/structures/C1/bridge.glb')) {
        void response.clone().arrayBuffer().then(bytes => {
          window.placementGlbMagic = new TextDecoder().decode(bytes.slice(0, 4));
        }).catch(() => { window.placementGlbMagic = 'read-error'; });
      }
      return response;
    };
  });
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    const host = new URL(route.request().url()).origin;
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({contentType:'image/png', body:tile, headers:{'Access-Control-Allow-Origin':'*'}});
    unexpected.push(host);
    return route.abort();
  });
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button',{name:'Đăng nhập'}).click();
    await page.getByRole('button',{name:'Duyệt bản vẽ'}).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Đặt cầu mẫu');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(path.resolve(__dirname,'../../../samples/drawing/tuyen_mau.xml'));
    await page.getByTestId('drawing-process').click({timeout:30000});
    await page.getByTestId('drawing-viewer').waitFor({timeout:30000});

    // Observe the real Cesium camera command, not the sidebar highlight.
    await page.evaluate(async () => {
      const url = performance.getEntriesByType('resource').find(e =>
        new URL(e.name).pathname.endsWith('/deps/cesium.js'))?.name;
      const camera = (window.Cesium ?? (url && await import(url)))?.Camera?.prototype;
      if (!camera) throw new Error('Không tìm thấy Camera của Cesium');
      const original = camera.flyToBoundingSphere;
      window.placementCameraTargets = [];
      camera.flyToBoundingSphere = function (bounds, options) {
        window.placementCameraTargets.push([bounds.center.x, bounds.center.y, bounds.center.z]);
        return original.call(this, bounds, options);
      };
    });
    const cameraTargetAfter = async action => {
      const count = await page.evaluate(() => window.placementCameraTargets.length);
      await action();
      await page.waitForFunction(count => window.placementCameraTargets.length > count, count);
      return page.evaluate(() => window.placementCameraTargets.at(-1));
    };
    const row = page.getByTestId('violation-row').first();
    const findingTarget = await cameraTargetAfter(() => row.click());
    const assertFindingFocus = async (elsewhere, description) => {
      assert.notDeepEqual(elsewhere, findingTarget, 'Hai vị trí trong bộ mẫu phải khác nhau');
      await page.getByRole('tab',{name:'Kiểm tiêu chuẩn'}).click();
      const target = await cameraTargetAfter(() => row.click());
      await page.getByRole('tab',{name:'Đặt cầu'}).click();
      assert.deepEqual(target, findingTarget, description);
    };

    const started = Date.now();
    await page.getByRole('tab',{name:'Đặt cầu'}).click({timeout:7000});
    await page.getByText('Đã có tệp mô hình hạ tầng (JSON)',{exact:true}).click();
    await page.getByLabel('Mô hình hạ tầng JSON').setInputFiles(path.resolve(__dirname,'../../../samples/drawing/cau_mau_s204.json'));
    await page.getByLabel('Cầu cần hiển thị').selectOption('C1');
    await page.getByLabel('Phương pháp đặt').selectOption('snap');
    await page.getByLabel('Điểm thiết kế 1 (Đông, Bắc)').fill('500000,2300000');
    await page.getByLabel('Tim đường tham chiếu').fill('105.82,21.0\n105.83,21.0');
    await page.getByRole('button',{name:'Bấm bản đồ chọn điểm 1'}).click();
    await page.getByTestId('drawing-viewer').locator('canvas').click({position:{x:180,y:180}});
    assert.match(await page.getByLabel('Điểm chọn trên bản đồ 1').inputValue(), /,/, 'Bấm bản đồ cập nhật tọa độ');
    await page.getByLabel('Điểm chọn trên bản đồ 1').fill('105.825,21.0001');
    await page.getByLabel('Xoay thêm (°)').fill('5');
    await page.getByLabel('Nâng thêm (m)').fill('1');
    await page.getByRole('button',{name:'Xem trước phép đặt'}).click();
    await page.getByText('Khoảng cách tới tim đường', {exact:false}).waitFor();
    await page.getByLabel('Xoay thêm (°)').fill('10');
    const [saved, glb] = await Promise.all([
      page.waitForResponse(r=>r.url().endsWith('/infra/placement')),
      page.waitForResponse(r=>r.url().includes('/structures/C1/bridge.glb')),
      page.getByRole('button',{name:'Lưu vị trí và xem cầu'}).click(),
    ]);
    assert.equal(saved.status(),200);
    assert.equal(saved.request().postDataJSON().rotate_deg,10);
    assert.equal(glb.status(),200);
    assert.ok((await glb.request().headerValue('authorization'))?.startsWith('Bearer '),
      'Tải GLB qua phiên đăng nhập');
    await page.waitForFunction(() => typeof window.placementGlbMagic === 'string');
    assert.equal(await page.evaluate(() => window.placementGlbMagic), 'glTF');
    await page.getByText('Đã hiển thị cầu 3D.',{exact:true}).waitFor();
    assert.ok(Date.now()-started < 120000,'Đặt cầu mẫu vượt 2 phút');
    const bridgeTarget = await page.evaluate(() => window.placementCameraTargets.at(-1));
    await assertFindingFocus(bridgeTarget, 'Chọn lại dòng phải rời góc nhìn cầu');
    await page.getByText('Lớp hiện trạng thử nghiệm',{exact:true}).click();
    const metro = page.getByRole('checkbox',{name:'Metro mẫu'});
    const siteTarget = await cameraTargetAfter(() => metro.check());
    await assertFindingFocus(siteTarget, 'Chọn lại dòng phải rời góc nhìn metro');
    assert.equal(await metro.isChecked(), true, 'Đổi góc nhìn không được tắt lớp metro');
    await page.getByText('Đã hiển thị cầu 3D.',{exact:true}).waitFor();

    await page.getByLabel('Phương pháp đặt').selectOption('two_anchors');
    await page.getByLabel('Điểm thiết kế 2 (Đông, Bắc)').fill('500060,2300000');
    await page.getByLabel('Điểm chọn trên bản đồ 2').fill('106.0,21.3');
    await page.getByRole('button',{name:'Xem trước phép đặt'}).click();
    await page.getByText(/Khoảng cách hai điểm neo là/).first().waitFor({timeout:7000});
    assert.equal(await page.getByRole('button',{name:'Lưu vị trí và xem cầu'}).isEnabled(),false);
    await page.getByLabel('Điểm chọn trên bản đồ 1').fill('105.0018815717,20.7926664283');
    await page.getByLabel('Điểm chọn trên bản đồ 2').fill('105.0024579272,20.7926664210');
    await page.getByRole('button',{name:'Lưu vị trí và xem cầu'}).waitFor();
    await page.waitForFunction(()=>document.querySelector('.placement-panel button.p')?.disabled===false);
    await page.getByText('Sai số neo: 0.000 m.',{exact:false}).waitFor();
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(errors,[]);
    console.log('PASS S2-04: khớp tim đường, tự tính lại góc, đặt cầu GLB dưới 2 phút, lỗi hai neo không cho lưu.');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
