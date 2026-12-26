// Luồng: DXF có tên lớp lạ → người dùng chọn nét làm tim tuyến → kiểm được bình đồ. Bản vẽ là mẫu giả.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const sample = path.resolve(__dirname, '../../../samples/drawing/binh_do_lop_la.dxf');
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
  page.setDefaultTimeout(20000);
  const unexpected = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    const host = new URL(route.request().url()).origin;
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({ contentType: 'image/png', body: tile, headers: { 'Access-Control-Allow-Origin': '*' } });
    unexpected.push(host);
    return route.abort();
  });
  if (out) fs.mkdirSync(out, { recursive: true });
  const shot = async (name, fullPage = false) => { if (out) await page.screenshot({ path: path.join(out, name + '.png'), fullPage }); };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('DXF lớp lạ');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(sample);

    const pick = page.getByTestId('dxf-pick');
    const rows = pick.locator('tbody tr');
    await rows.nth(3).waitFor();
    assert.equal(await rows.count(), 4); // khung bản vẽ khép kín không được liệt kê
    assert.match(await rows.first().innerText(), /C-ROAD-CNTR/);
    assert.match(await rows.nth(3).innerText(), /GHI_CHU[\s\S]*không khớp hệ/);
    assert.equal(await rows.nth(3).getByRole('radio').isDisabled(), true);
    const use = pick.getByRole('button', { name: 'Dùng nét này làm tim tuyến' });
    assert.equal(await use.isDisabled(), true); // hệ thống không tự chọn thay
    assert.equal(await page.getByTestId('drawing-process').isDisabled(), true);
    await rows.first().getByRole('radio').check();
    await page.getByRole('button', { name: 'Phóng tới tuyến' }).click();
    await page.waitForTimeout(1500);
    await shot('chon-net');
    await use.click();
    await pick.waitFor({ state: 'detached' });
    await page.getByText('Cảnh báo khác', { exact: false }).click();
    await page.getByText('lớp C-ROAD-CNTR, nét số 1', { exact: false }).first().waitFor();
    await page.getByTestId('drawing-process').click();
    await page.getByText('H-RMIN').first().waitFor({ timeout: 60000 });

    // Bản vẽ milimét quanh gốc tọa độ, trên khung điện thoại: người dùng đặt hai đầu nét lên bản đồ.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('DXF tọa độ cục bộ');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/binh_do_cuc_bo.dxf'));
    await rows.first().waitFor();
    assert.match(await rows.first().innerText(), /TIM_TUYEN[\s\S]*cần tự đặt lên bản đồ/);
    await rows.first().getByRole('radio').check();
    await page.getByTestId('dxf-shape').waitFor();
    assert.equal(await use.isDisabled(), true);
    const canvas = page.locator('.site-map canvas').first();
    await canvas.click({ position: { x: 120, y: 200 } });
    await page.waitForTimeout(400);
    await canvas.click({ position: { x: 240, y: 160 } });
    await page.getByTestId('dxf-distance').waitFor();
    const place = async (label, text) => { const box = pick.getByLabel(label); await box.fill(text); await box.press('Enter'); };
    await place('1. Điểm đầu tuyến', '105.9, 20.6');
    await place('2. Điểm cuối tuyến', '105.9028, 20.6010');
    await pick.getByText('319,5 m').waitFor();
    assert.equal(await page.getByTestId('dxf-unit').inputValue(), '0.001'); // đơn vị suy từ khoảng cách hai điểm
    for (const box of [await use.boundingBox(), await page.getByTestId('dxf-unit').boundingBox()]) assert.ok(box.height >= 43.5, `chỉ cao ${box.height}px`);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'tràn ngang');
    await pick.scrollIntoViewIfNeeded();
    await shot('dat-ban-do', true);
    await page.getByTestId('dxf-unit').selectOption('1');
    await pick.locator('.msg.warning', { hasText: 'chênh' }).waitFor(); // chọn sai đơn vị thì cảnh báo
    await page.getByTestId('dxf-unit').selectOption('0.001');
    const drawn = () => page.getByTestId('dxf-shape').locator('polyline').getAttribute('points');
    const before = await drawn();
    await pick.getByLabel('Lật hình', { exact: false }).check();
    assert.notEqual(await drawn(), before);
    await pick.getByText('319,5 m').waitFor(); // lật không đổi kích thước
    await shot('lat-hinh', true);
    const sent = page.waitForRequest(r => r.method() === 'POST' && /\/files\?/.test(r.url()));
    await use.click();
    assert.match((await sent).url(), /unit_m=0\.001&swap_axes=true/);
    await pick.waitFor({ state: 'detached' });
    await page.getByTestId('drawing-process').click();
    await page.getByText('H-RMIN').first().waitFor({ timeout: 60000 });
    await shot('da-dat', true);

    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log('PASS DXF: liệt kê nét trên lớp lạ, người dùng chọn tim tuyến, bắt được bán kính nhỏ; đặt bản vẽ milimét tọa độ cục bộ lên bản đồ bằng hai điểm.');
  } catch (error) { await shot('loi', true); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
