// Cầu vượt gần Ngã Tư Sở, Hà Nội: tự vẽ tuyến có đỉnh trắc dọc, khai báo cầu bằng biểu mẫu, kiểm giao cắt, tải IFC.
// Vị trí nhánh Láng, Trường Chinh và mọi cao độ, kích thước là giả định minh họa, không phải số liệu công trình thật.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
const junction = [105.8205, 21.0033];
const M_LAT = 110750, M_LON = 103930; // mét mỗi độ quanh vĩ độ 21
const metres = (a, b) => Math.hypot((a[0] - b[0]) * M_LON, (a[1] - b[1]) * M_LAT);

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: out ? { width: 1440, height: 900 } : { width: 1180, height: 700 }, serviceWorkers: 'block', acceptDownloads: true });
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
  const shot = async name => {
    if (!out) return;
    fs.mkdirSync(out, { recursive: true });
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(out, name + '.png') });
  };
  const tab = name => page.getByRole('tab', { name }).click();
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();

    // Hai dự án mẫu: một lần bấm là có kết quả.
    await page.getByTestId('sample-highway').click();
    await page.getByTestId('review-summary').getByText('8 phát hiện', { exact: false }).waitFor({ timeout: 60000 });
    await shot('0-mau-cao-toc');
    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await page.getByTestId('sample-flyover').click();
    await page.getByText('Đã hiển thị cầu 3D.', { exact: true }).waitFor({ timeout: 60000 });
    await shot('0-mau-cau-vuot');
    // Tầm nhìn: để trống hai cao độ thì báo thiếu, nhập số thử thì đo được trên trắc dọc.
    await tab('Kiểm tiêu chuẩn');
    const sight = page.locator('.sight-panel');
    await sight.getByRole('button', { name: 'Đo tầm nhìn' }).click();
    await sight.locator('[data-part=profile][data-status=insufficient_data]').waitFor();
    await sight.getByLabel('Cao độ mắt người lái (m)').fill('1,0');
    await sight.getByLabel('Cao độ vật cần thấy (m)').fill('0,1');
    await sight.getByRole('button', { name: 'Đo tầm nhìn' }).click();
    await sight.getByRole('alert').getByText('Ghi nguồn', { exact: false }).waitFor();
    await sight.getByLabel('Nguồn của hai cao độ').fill('số thử');
    await sight.getByRole('button', { name: 'Đo tầm nhìn' }).click();
    await sight.locator('[data-part=profile][data-status=met]').waitFor();
    assert.match(await sight.getByRole('status').textContent(), /40 km\/h: 40 m/);
    await sight.getByText('đã được ghi lại').waitFor();
    // Mẫu có đường cong tại nút nên bình đồ cũng đo được, chỉ còn thiếu dữ liệu nhà và vật ven đường.
    assert.doesNotMatch(await sight.locator('[data-part=plan]').textContent(), /gãy góc/);
    if (out) { await sight.scrollIntoViewIfNeeded(); await shot('0-tam-nhin'); }
    await page.getByRole('button', { name: 'Dự án mới' }).click();

    const name = 'Cầu vượt Ngã Tư Sở (giả định) ' + Date.now().toString(36);
    await page.getByPlaceholder('Tên tuyến đường').fill(name);
    await page.getByLabel('Khu vực và hệ tọa độ dự án').selectOption('Hà Nội');
    await page.getByTestId('drawing-new-project').click();
    await page.getByRole('button', { name: 'Tự vẽ' }).click();

    // Đưa khung nhìn tới nút bằng chính camera của Cesium (bắt được khi bấm thử một điểm), rồi bấm ba điểm của tuyến.
    const canvas = page.locator('.site-map canvas');
    await canvas.scrollIntoViewIfNeeded();
    const box = await canvas.boundingBox();
    const at = { x: box.x + box.width / 2, y: box.y + box.height / 2 };
    await page.evaluate(async () => {
      const url = performance.getEntriesByType('resource').find(e => new URL(e.name).pathname.endsWith('/deps/cesium.js'))?.name;
      window.cesiumForTest = window.Cesium ?? await import(url);
      const camera = window.cesiumForTest.Camera.prototype, original = camera.pickEllipsoid;
      camera.pickEllipsoid = function (...args) { window.cameraForTest = this; return original.apply(this, args); };
    });
    await page.mouse.click(at.x, at.y);
    await page.waitForFunction(() => window.cameraForTest);
    await page.evaluate(([lon, lat]) => window.cameraForTest.setView({
      destination: window.cesiumForTest.Rectangle.fromDegrees(lon - 0.004, lat - 0.0033, lon + 0.004, lat + 0.0033) }), junction);
    await page.getByRole('button', { name: 'Xóa tuyến' }).click();
    await page.waitForTimeout(500);
    const degrees = Math.max(0.008 / box.width, 0.0066 / box.height); // mỗi điểm ảnh, theo khung vừa đặt
    for (const [lon, lat] of [[-0.00193, 0.00152], [0, 0], [0.00168, -0.00152]])
      await page.mouse.click(at.x + lon / degrees, at.y - lat / degrees, { delay: 20 });
    const length = Number((await page.getByTestId('route-length').textContent()).replace(/\./g, '').replace(',', '.'));
    assert.ok(length > 400 && length < 600, 'Tuyến dài 400 đến 600 m, đang là ' + length);

    // Đường cong nằm: quá lớn thì chặn trên biểu mẫu, vừa đoạn thì tuyến ngắn đi một chút.
    const radius = page.getByLabel('Bán kính tại đỉnh 1', { exact: true });
    await radius.fill('90000');
    await page.getByText('đường cong cần', { exact: false }).waitFor();
    await radius.fill('600');
    await page.getByLabel('Chiều dài chuyển tiếp tại đỉnh 1', { exact: true }).fill('20');
    assert.equal(await page.getByText('đường cong cần', { exact: false }).count(), 0);
    // Có chuyển tiếp thì đoạn nối siêu cao đi theo chuyển tiếp, không hỏi chiều dài riêng.
    await page.getByLabel('Siêu cao tại đỉnh 1', { exact: true }).fill('4');
    assert.equal(await page.getByLabel('Đoạn nối siêu cao tại đỉnh 1', { exact: true }).count(), 0);

    // Trắc dọc: bằng, lên dốc, qua nút, xuống dốc. Đỉnh sai thứ tự phải bị chặn ngay trên biểu mẫu.
    await page.getByLabel('Cao độ đầu (m)').fill('6.5');
    await page.getByLabel('Cao độ cuối (m)').fill('6.5');
    await page.getByLabel('Dốc ngang ra hai mép (%)').fill('2');
    const top = Math.round(length / 2);
    const vertices = [[top - 150, 6.5, 50], [top, 14, 110], [top + 150, 6.5, 50]];
    for (const [i, row] of vertices.entries()) {
      await page.getByRole('button', { name: 'Thêm đỉnh' }).click();
      for (const [k, label] of ['Lý trình', 'Cao độ', 'Chiều dài cong đứng'].entries())
        await page.getByLabel(`${label} đỉnh ${i + 1}`, { exact: true }).fill(String(row[k]));
    }
    await page.getByLabel('Tôi đã kiểm tra').check();
    await page.getByLabel('Lý trình đỉnh 3').fill('10');
    await page.getByText('Đỉnh 3: lý trình phải lớn hơn', { exact: false }).waitFor();
    assert.equal(await page.getByTestId('drawing-process').isEnabled(), false);
    await page.getByLabel('Lý trình đỉnh 3').fill(String(top + 150));
    await page.getByLabel('Tôi đã kiểm tra').check();
    await page.locator('.profile-chart text', { hasText: '+5,0%' }).waitFor();
    await page.getByRole('region', { name: 'Trắc dọc' }).scrollIntoViewIfNeeded();
    await shot('1-trac-doc');
    // Đường một chiều: số đã nhập ở ô bị ẩn không được gửi đi. Chặn lần gửi này rồi bỏ dấu để làm tiếp đường hai chiều.
    await page.getByLabel('Dải phân cách (m)').fill('2');
    await page.getByLabel('Đường một chiều').check();
    await page.getByLabel('Tổng số làn').waitFor();
    assert.equal(await page.getByTestId('drawing-process').isEnabled(), false, 'Đổi chiều thì phải xác nhận lại');
    await page.getByLabel('Tôi đã kiểm tra').check();
    await page.route('**/sketch', route => route.fulfill({ status: 422, contentType: 'application/json', body: '{"detail":"chặn để thử"}' }));
    const [oneWay] = await Promise.all([page.waitForRequest(r => r.url().endsWith('/sketch')), page.getByTestId('drawing-process').click()]);
    const { one_way, median_width, right, section_changes } = oneWay.postDataJSON();
    assert.deepEqual({ one_way, median_width, right, section_changes }, { one_way: true, median_width: 0, right: null, section_changes: [] });
    await page.getByText('chặn để thử').waitFor();
    await page.unroute('**/sketch');
    await page.getByLabel('Đường một chiều').uncheck();
    await page.getByLabel('Dải phân cách (m)').fill('');
    await page.getByLabel('Tôi đã kiểm tra').check();
    const [sent] = await Promise.all([
      page.waitForRequest(r => r.url().endsWith('/sketch')),
      page.getByTestId('drawing-process').click(),
    ]);
    const sketch = sent.postDataJSON();
    assert.ok(metres(sketch.points[1], junction) < 60, 'Đỉnh giữa nằm tại nút Ngã Tư Sở');
    assert.deepEqual(sketch.curves, [{ point: 1, radius: 600, spiral: 20, superelevation: 4 }]);
    assert.equal(sketch.one_way, false);
    assert.deepEqual([sketch.crown_pct, sketch.shoulder_width, sketch.median_width], [2, 0, 0]); // lề, phân cách để trống
    assert.deepEqual(sketch.profile[1], { sta: top, elev: 14, curve_length: 110 });
    await page.getByTestId('drawing-viewer').waitFor({ timeout: 30000 });

    // Khai báo cầu. Thiếu số liệu thì máy chủ liệt kê đúng chỗ thiếu.
    await tab('Đặt cầu');
    const form = page.locator('.bridge-form');
    assert.equal(await form.getByRole('button', { name: 'Tải IFC 4.3' }).isEnabled(), false);
    await form.getByRole('button', { name: 'Dựng cầu' }).click();
    await form.getByText('thiếu lý trình đầu cầu', { exact: false }).waitFor();
    const fill = (label, value) => form.getByLabel(label, { exact: true }).fill(String(value));
    await fill('Lý trình đầu cầu (m)', top - 85);
    await fill('Cao độ nền phẳng (m)', 6);
    const spans = [[2, 30, 1.5], [1, 50, 1.9], [2, 30, 1.5]];
    for (const [i, [count, size, depth]] of spans.entries()) {
      if (i) await form.getByRole('button', { name: 'Thêm dòng nhịp' }).click();
      await fill(`Số nhịp giống nhau, dòng ${i + 1}`, count);
      await fill(`Chiều dài nhịp, dòng ${i + 1}`, size);
      await fill(`Loại dầm, dòng ${i + 1}`, 'Dầm hộp bê tông');
      await fill(`Chiều cao kết cấu nhịp, dòng ${i + 1}`, depth);
    }
    for (const [name, type, along] of [['Trụ giữa nhịp', 'Trụ đặc', 1.8], ['Mố hai đầu', 'Mố chữ U', 3],
      ['Cầu dẫn đầu', 'Tường chắn có cốt', 45], ['Cầu dẫn cuối', 'Tường chắn có cốt', 45]]) {
      await fill('Loại: ' + name, type);
      await fill('Dọc tuyến: ' + name, along);
    }
    await fill('Ngang tuyến: Trụ giữa nhịp', 5);
    await form.getByText('5 nhịp, dài 170 m', { exact: false }).waitFor();
    await form.getByRole('button', { name: 'Dựng cầu' }).click();
    await form.getByText('5 nhịp, 4 trụ, 2 mố, 2 đoạn cầu dẫn', { exact: false }).waitFor();
    await page.getByText('Đã hiển thị cầu 3D.', { exact: true }).waitFor({ timeout: 30000 });
    await page.waitForTimeout(1200);
    await shot('2-cau-3d');

    // Giao cắt dùng được ngay: vật thấp lọt dưới cầu, vật cao chạm bản mặt.
    await tab('Giao cắt');
    const panel = page.locator('.clearance-panel');
    assert.equal(await panel.getByLabel('Cao độ nền giả định (m)').inputValue(), '6', 'Lấy sẵn cao độ nền đã khai');
    await page.getByTestId('mode-toggle').click(); // vẽ trên bình đồ 2D: khung nhìn vẫn ở giữa cầu
    const view = page.getByTestId('drawing-viewer').locator('canvas');
    await view.scrollIntoViewIfNeeded();
    const size = await view.boundingBox();
    const obstacle = async (low, high, dx) => {
      await panel.getByLabel('Cao độ đáy vật cản (m)').fill(String(low));
      await panel.getByLabel('Cao độ đỉnh vật cản (m)').fill(String(high));
      await panel.getByRole('button', { name: 'Vẽ vật cản trên bản đồ' }).click();
      for (const [x, y] of [[-12, -12], [12, -12], [12, 12], [-12, 12]])
        await page.mouse.click(size.x + size.width / 2 + dx + x, size.y + size.height / 2 + dx * 0.9 + y, { delay: 20 });
      await panel.getByRole('button', { name: 'Khép vật cản (4 điểm)' }).click();
    };
    await obstacle(6, 9, 0);
    await obstacle(6, 13.5, 22);
    await panel.getByRole('button', { name: 'Kiểm giao cắt' }).click();
    await panel.getByTestId('clearance-report').waitFor();
    const rows = await panel.locator('tbody tr').evaluateAll(list => list.map(r => [
      r.querySelector('button').textContent, r.cells[1].textContent, r.dataset.result]));
    assert.deepEqual(rows, [['Vật cản 2', 'C1/deck', 'intersects'], ['Vật cản 1', 'C1/deck', 'no_intersection']]);
    if (out) await page.getByTestId('mode-toggle').click();
    await shot('3-giao-cat');
    await panel.getByText('đã được ghi lại').waitFor();
    const [printed] = await Promise.all([page.context().waitForEvent('page'), page.getByTestId('open-report').click()]);
    const crossings = printed.locator('table').filter({ hasText: 'Khoảng hở đứng' }).locator('tbody tr');
    await crossings.first().waitFor();
    assert.deepEqual(await crossings.evaluateAll(list => list.map(r => [r.cells[0].textContent, r.cells[2].textContent])),
      [['Vật cản 2 (Vật cản tự khai)', 'Giao nhau'], ['Vật cản 1 (Vật cản tự khai)', 'Không giao']]);
    await printed.emulateMedia({ media: 'print' });
    await printed.setViewportSize({ width: 680, height: 900 });
    assert.equal(await printed.evaluate(() => [...document.querySelectorAll('td,th,p')].filter(e => e.scrollWidth > e.clientWidth + 1).length), 0);
    if (out) await printed.pdf({ path: path.join(out, 'bao-cao.pdf'), preferCSSPageSize: true });
    await printed.close();

    await tab('Đặt cầu');
    const [file] = await Promise.all([page.waitForEvent('download'), form.getByRole('button', { name: 'Tải IFC 4.3' }).click()]);
    const ifc = fs.readFileSync(await file.path(), 'utf8');
    assert.ok(ifc.startsWith('ISO-10303-21') && ifc.includes('IFC4X3_ADD2'));
    assert.equal(ifc.split('IFCSLAB(').length - 1, 5);
    await form.getByText('Đã tải tệp IFC 4.3.').waitFor();

    // Mở lại dự án đã lưu: cầu và số liệu đã khai trở lại.
    await page.getByRole('button', { name: 'Dự án mới' }).click();
    await page.getByRole('listitem').filter({ hasText: name }).getByRole('button').first().click();
    await page.getByText('Đã hiển thị cầu 3D.', { exact: true }).waitFor({ timeout: 30000 });
    await tab('Đặt cầu');
    assert.equal(await form.getByLabel('Lý trình đầu cầu (m)').inputValue(), String(top - 85));
    assert.equal(await form.getByLabel('Số nhịp giống nhau, dòng 3').inputValue(), '2');
    await shot('4-mo-lai');
    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log('PASS S2: vẽ cầu vượt có trắc dọc, khai báo cầu bằng biểu mẫu, kiểm giao cắt, tải IFC, mở lại dự án.');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
