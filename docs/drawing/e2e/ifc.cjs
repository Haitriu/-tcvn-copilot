// Luồng: IFC chỉ có hình khối bị từ chối → IFC nhiều tuyến, người dùng chọn → kiểm được bình đồ và trắc dọc.
// E2E_IFC: thư mục do make_ifc_sample.py sinh ra, gồm hinh_khoi.ifc, nhieu_tuyen.ifc, tuyen_mau.ifc (tệp giả).
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const file = name => path.join(process.env.E2E_IFC, name);
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    const host = new URL(route.request().url()).origin;
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({ contentType: 'image/png', body: tile, headers: { 'Access-Control-Allow-Origin': '*' } });
    return route.abort();
  });
  if (out) fs.mkdirSync(out, { recursive: true });
  const shot = async (name, fullPage = false) => { if (out) await page.screenshot({ path: path.join(out, name + '.png'), fullPage }); };
  const project = async name => {
    await page.getByPlaceholder('Tên tuyến đường').fill(name);
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').waitFor({ state: 'attached' });
  };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await project('IFC nhiều tuyến');
    await page.getByTestId('drawing-upload').setInputFiles(file('hinh_khoi.ifc'));
    await page.getByRole('alert').filter({ hasText: 'chỉ có hình khối' }).waitFor();
    await shot('ifc-hinh-khoi');

    await page.getByTestId('drawing-upload').setInputFiles(file('nhieu_tuyen.ifc'));
    const pick = page.getByTestId('dxf-pick');
    const rows = pick.locator('tbody tr');
    await rows.nth(1).waitFor();
    assert.match(await rows.nth(1).innerText(), /Tuyến chính[\s\S]*807,1/);
    assert.equal(await page.getByTestId('drawing-process').isDisabled(), true); // không tự chọn thay
    await rows.nth(1).getByRole('radio').check();
    await page.getByRole('button', { name: 'Phóng tới tuyến' }).click();
    await page.waitForTimeout(1500);
    await shot('ifc-chon-tuyen');
    await pick.getByRole('button', { name: 'Dùng tuyến này làm tim tuyến' }).click();
    await pick.waitFor({ state: 'detached' });
    await page.getByTestId('drawing-process').click();
    await page.getByRole('tab', { name: 'Đặt cầu' }).waitFor({ timeout: 60000 });
    await page.waitForTimeout(2000);
    await shot('ifc-chi-tim-tuyen', true);

    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await project('IFC đủ mặt cắt');
    await page.getByTestId('drawing-upload').setInputFiles(file('tuyen_mau.ifc'));
    await page.getByText('Đã tải lên', { exact: false }).waitFor();
    await page.getByTestId('drawing-process').click();
    await page.getByText('H-RMIN').first().waitFor({ timeout: 60000 });
    await page.getByRole('button', { name: 'Tải mô hình 3D GLB' }).waitFor();
    await page.waitForTimeout(4000);
    await shot('ifc-day-du', true);
    await page.getByRole('tab', { name: 'Đặt cầu' }).click();
    await page.waitForTimeout(1000);
    await shot('ifc-dat-cau', true);

    // LandXML nhiều tuyến: chèn một tuyến phụ trước tuyến mẫu, người dùng chọn tuyến thứ hai.
    const xml = fs.readFileSync(path.join(__dirname, '../../../samples/drawing/tuyen_sach.xml'), 'utf8');
    const side = '<Alignment name="Tuyến phụ" staStart="0"><CoordGeom><Line><Start>2300000 500000</Start><End>2300400 500000</End></Line></CoordGeom></Alignment>';
    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await project('LandXML nhiều tuyến');
    await page.getByTestId('drawing-upload').setInputFiles({ name: 'hong.xml', mimeType: 'text/xml', buffer: Buffer.from('<LandXML/>') });
    await page.getByRole('alert').filter({ hasText: 'LandXML 1.1 hoặc 1.2' }).waitFor();
    await page.getByTestId('drawing-upload').setInputFiles({ name: 'nhieu_tuyen.xml', mimeType: 'text/xml',
      buffer: Buffer.from(xml.replace('<Alignment ', side + '<Alignment ')) });
    await rows.nth(1).waitFor();
    assert.match(await rows.nth(0).innerText(), /Tuyến phụ[\s\S]*400/);
    await rows.nth(1).getByRole('radio').check();
    await shot('landxml-chon-tuyen');
    await pick.getByRole('button', { name: 'Dùng tuyến này làm tim tuyến' }).click();
    await pick.waitFor({ state: 'detached' });
    await page.getByTestId('drawing-process').click();
    await page.getByRole('button', { name: 'Tải mô hình 3D GLB' }).waitFor({ timeout: 60000 });

    // LandXML một tuyến dùng tọa độ công trường, trên khung điện thoại: người dùng đặt hai đầu tuyến lên bản đồ.
    await page.setViewportSize({ width: 390, height: 844 });
    const local = xml.replace(/<(Start|End|Center)>(\S+) (\S+)<\/\1>/g,
      (_, tag, north, east) => `<${tag}>${(north - 2278933.693).toFixed(9)} ${(east - 594138.857).toFixed(9)}</${tag}>`);
    assert.notEqual(local, xml);
    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await project('LandXML tọa độ công trường');
    await page.getByTestId('drawing-upload').setInputFiles({ name: 'cong_truong.xml', mimeType: 'text/xml', buffer: Buffer.from(local) });
    await pick.getByRole('heading', { name: 'Tuyến này nằm ở đâu?' }).waitFor();
    assert.match(await rows.first().innerText(), /cần tự đặt lên bản đồ/);
    await rows.first().getByRole('radio').check();
    const use = pick.getByRole('button', { name: 'Dùng tuyến này làm tim tuyến' });
    assert.equal(await use.isDisabled(), true);
    const put = async (label, text) => { const box = pick.getByLabel(label); await box.fill(text); await box.press('Enter'); };
    await page.locator('.site-map canvas').first().click({ position: { x: 120, y: 200 } });
    await put('1. Điểm đầu tuyến', '105.9, 20.6');
    await put('2. Điểm cuối tuyến', '105.915, 20.604');
    await page.getByTestId('dxf-distance').waitFor();
    // Tệp đã ghi đơn vị và thứ tự tọa độ nên không hỏi lại.
    assert.equal(await page.getByTestId('dxf-unit').count() + await pick.getByLabel('Lật hình', { exact: false }).count(), 0);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'tràn ngang');
    await pick.scrollIntoViewIfNeeded();
    await shot('landxml-dat-ban-do', true);
    await use.click();
    await pick.waitFor({ state: 'detached' });
    await page.getByTestId('drawing-process').click();
    await page.getByRole('button', { name: 'Tải mô hình 3D GLB' }).waitFor({ timeout: 60000 });
    await shot('landxml-da-dat', true);
    assert.deepEqual(errors, []);
    console.log('PASS IFC: từ chối tệp hình khối, chọn một trong nhiều tuyến, kiểm và dựng 3D từ IFC; chọn tuyến trong LandXML; đặt LandXML tọa độ công trường lên bản đồ.');
  } catch (error) { await shot('loi', true); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
