// Dựng cầu vượt từ một câu: đọc câu, chọn tĩnh không, chọn tuyến trên bản đồ, dựng 3D và có kết quả kiểm.
const { chromium, devices } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT, phone = !!process.env.E2E_PHONE;
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ ...(phone ? devices['iPhone 13'] : { viewport: { width: 1180, height: 800 } }), serviceWorkers: 'block' });
  page.setDefaultTimeout(30000);
  const unexpected = [], errors = [], asked = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    const host = new URL(route.request().url()).origin;
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({ contentType: 'image/png', body: tile, headers: { 'Access-Control-Allow-Origin': '*' } });
    if (host === 'https://nominatim.openstreetmap.org') {
      const q = new URL(route.request().url()).searchParams;
      asked.push(q.get('q'));
      assert.equal(q.get('countrycodes'), 'vn');
      return route.fulfill({ headers: { 'Access-Control-Allow-Origin': '*' }, json: q.has('polygon_geojson') ? [{ place_id: 9, lat: '21', lon: '105.8', display_name: q.get('q'), boundingbox: ['20.9', '21.1', '105.7', '105.9'],
          geojson: { type: 'LineString', coordinates: q.get('q') === 'đường Láng' ? [[105.80, 21.013], [105.83, 20.998]] : [[105.80, 20.988], [105.83, 21.013]] } }]
        : q.get('q') === 'đường Nguyễn Trãi' ? [{ place_id: 1, lat: '20.995', lon: '105.81',
        display_name: 'Đường Nguyễn Trãi, Thanh Xuân, Hà Nội, Việt Nam', boundingbox: ['20.95', '21.04', '105.75', '105.87'] }] : [] });
    }
    unexpected.push(host);
    return route.abort();
  });
  const shot = async name => {
    if (!out) return;
    fs.mkdirSync(out, { recursive: true });
    await page.waitForTimeout(800);
    await page.screenshot({ path: path.join(out, (phone ? 'dt-' : '') + name + '.png') });
  };
  const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Trang bị tràn ngang');
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();

    const brief = page.getByTestId('brief'), sentence = page.getByLabel('Mô tả cầu vượt');
    await sentence.fill('vẽ nhà phố 2 tầng');
    await page.getByRole('button', { name: 'Đọc câu' }).click();
    await brief.getByRole('alert').getByText('mới dựng được cầu vượt').waitFor();
    // Cầu một chiều: đếm tổng số làn, bỏ ô dải phân cách; bỏ dấu thì về lại hai chiều.
    await sentence.fill('Cầu vượt một chiều 3 làn, 3 nhịp 30 m');
    await page.getByRole('button', { name: 'Đọc câu' }).click();
    assert.equal(await brief.getByLabel('Tổng số làn').inputValue(), '3');
    assert.ok(await brief.getByLabel('Cầu một chiều').isChecked());
    assert.equal(await brief.getByLabel('Dải phân cách (m)').count(), 0);
    await fits();
    await shot('0-mot-chieu');
    await brief.getByLabel('Cầu một chiều').uncheck();
    await brief.getByLabel('Số làn mỗi chiều').waitFor();
    await brief.getByLabel('Dải phân cách (m)').waitFor();
    await sentence.fill('Cầu vượt 3 nhịp 30 m, 4 làn xe, sơn màu xanh, bắc qua 1 đoạn đường từ Láng qua Nguyễn Trãi, Hà Nội');
    await page.getByRole('button', { name: 'Đọc câu' }).click();
    await page.getByTestId('brief-unread').getByText('sơn màu xanh').waitFor();
    assert.equal(await brief.getByRole('alert').count(), 0);
    assert.equal(await brief.getByLabel('Các nhịp (m)').inputValue(), '30 + 30 + 30');
    assert.equal(await brief.getByLabel('Số làn mỗi chiều').inputValue(), '2');
    const sources = await brief.locator('small').allTextContents();
    assert.deepEqual([sources[0], sources[1], sources[2], sources[3]], ['Cần chọn', 'Trong câu', 'Trong câu', 'Giả định']);
    await page.getByText('bắc qua 1 đoạn đường từ Láng qua Nguyễn Trãi', { exact: true }).waitFor();
    assert.equal(await page.getByTestId('sample-flyover').count(), 0, 'Đang làm nháp thì ẩn các phần khác');
    await fits();
    await shot('1-cau');

    await page.getByTestId('brief-clearance').getByRole('button', { name: /đường cấp đô thị/ }).click();
    assert.equal(await brief.getByLabel('Khu vực').inputValue(), 'Hà Nội');
    assert.equal(await brief.getByTestId('brief-surface').inputValue(), '');  // không tự đoán loại mặt đường
    await brief.getByTestId('brief-surface').selectOption('be_tong');
    const length = page.getByTestId('brief-length'), build = page.getByTestId('brief-build'), confirm = page.getByLabel('Tôi đã xem lại số liệu và vị trí.');
    await length.getByText('Tuyến cần dài ít nhất').waitFor();
    const canvas = page.locator('.site-map canvas');
    await canvas.scrollIntoViewIfNeeded();
    const tap = async (dx, dy) => {
      const box = await canvas.boundingBox(), x = box.x + box.width / 2 + dx, y = box.y + box.height / 2 + dy;
      await (phone ? page.touchscreen.tap(x, y) : page.mouse.click(x, y));
    };
    await page.waitForTimeout(1000);
    // Tìm theo tên: chỉ gọi khi bấm, không thấy thì nói rõ, chọn kết quả thì bản đồ chuyển tới đó.
    const finder = page.getByTestId('place-search');
    assert.equal(await finder.getByLabel('Tìm địa điểm trên bản đồ').inputValue(), 'đường Láng');
    assert.deepEqual(asked, []);
    await finder.getByRole('button', { name: 'Tìm', exact: true }).click();
    await finder.getByText('Không thấy “đường Láng” quanh Hà Nội').waitFor();
    await finder.getByRole('button', { name: 'Tìm đường Nguyễn Trãi' }).click();
    await finder.getByRole('button', { name: /^Đường Nguyễn Trãi, Thanh Xuân/ }).click();
    assert.deepEqual(asked, ['đường Láng', 'đường Nguyễn Trãi']);
    await fits();
    await shot('1b-tim');
    // Hai đường giả cắt nhau tại 105,81875; 21,003625.
    await finder.getByRole('button', { name: 'Tới chỗ đường Láng gặp đường Nguyễn Trãi' }).click();
    await finder.getByText('Hãy đối chiếu trước khi đặt cầu.', { exact: false }).waitFor();
    await canvas.scrollIntoViewIfNeeded();
    const met = page.waitForRequest(r => r.url().endsWith('/drawing/brief/plan') && r.postDataJSON().points.length === 1);
    await tap(0, 0);
    const spot = (await met).postDataJSON().points[0];
    assert.ok(Math.abs(spot[0] - 105.81875) < .0003 && Math.abs(spot[1] - 21.003625) < .0003, `Phải tới chỗ hai đường gặp nhau: ${spot}`);
    await page.getByRole('button', { name: 'Chọn lại từ đầu' }).click();
    await finder.getByRole('button', { name: 'Tìm đường Nguyễn Trãi' }).click();
    await finder.getByRole('button', { name: /^Đường Nguyễn Trãi, Thanh Xuân/ }).click();
    await canvas.scrollIntoViewIfNeeded();
    const placed = page.waitForRequest(r => r.url().endsWith('/drawing/brief/plan') && r.postDataJSON().points.length === 1);
    await tap(0, 0);
    const [lon, lat] = (await placed).postDataJSON().points[0];
    assert.ok(Math.abs(lon - 105.81) < .005 && Math.abs(lat - 20.995) < .005, `Bản đồ phải tới nơi đã chọn: ${lon}, ${lat}`);
    await page.getByRole('button', { name: 'Chọn lại từ đầu' }).waitFor();
    await page.waitForTimeout(400);
    await canvas.scrollIntoViewIfNeeded();
    await tap(4, 0);
    await length.getByText('Hãy chọn tuyến dài hơn', { exact: false }).waitFor();
    assert.equal(await confirm.isDisabled(), true, 'Đoạn quá ngắn thì chưa dựng được');
    await page.getByRole('button', { name: 'Chọn lại từ đầu' }).click();
    await canvas.scrollIntoViewIfNeeded();
    await tap(-40, 20);
    await page.waitForTimeout(400);
    await canvas.scrollIntoViewIfNeeded();
    await tap(10, 30);
    await page.waitForTimeout(400);
    await canvas.scrollIntoViewIfNeeded();
    await tap(-30, 25); // quay đầu: phải báo cạnh bản đồ, bỏ điểm cuối là sửa được
    await length.getByText('quay đầu').waitFor();
    await page.getByRole('button', { name: 'Bỏ điểm cuối' }).click();
    await page.waitForTimeout(400);
    await canvas.scrollIntoViewIfNeeded();
    await tap(50, -20);
    await length.getByText('Bán kính cong: 600 m.').waitFor();
    await length.getByText('Dốc lên cầu').waitFor();
    assert.equal(await build.isDisabled(), true);
    await confirm.check();
    // Đổi số liệu thì phải xem lại và xác nhận lại.
    await brief.getByLabel('Bề rộng làn (m)').fill('3,75');
    await length.getByText('Dốc lên cầu').waitFor();
    assert.equal(await confirm.isChecked(), false);
    await confirm.check();
    // Cong nhỏ thì nhắc nhập siêu cao, thiếu đoạn nối thì nói rõ; nhập đủ mới dựng được.
    await brief.getByLabel('Bán kính cong (m)').fill('150');
    await length.getByText('nên cần siêu cao. Hãy nhập siêu cao', { exact: false }).waitFor();
    await brief.getByLabel('Siêu cao (%)', { exact: false }).fill('4');
    await length.getByText('Hãy nhập chiều dài đoạn nối siêu cao', { exact: false }).waitFor();
    await brief.getByLabel('Đoạn nối siêu cao (m)').fill('30');
    await length.getByText('Bán kính cong: 150 m, siêu cao 4 %.').waitFor();
    await fits();
    await confirm.check();
    await shot('2-vi-tri');
    const creating = page.waitForRequest(r => r.method() === 'POST' && r.url().endsWith('/drawing/projects'));
    await build.click();
    assert.equal((await creating).postDataJSON().surface, 'be_tong');

    await page.getByTestId('review-summary').waitFor({ timeout: 90000 });
    await page.getByText('Đã hiển thị cầu 3D.', { exact: true }).waitFor({ timeout: 60000 });
    assert.equal(await page.getByTestId('violation-row').filter({ hasText: /V-|X-LANE|H-SE/ }).count(), 0, 'Nháp không tự gây lỗi trắc dọc hay siêu cao');
    await fits();
    await shot('3-ket-qua');
    await page.getByTestId('open-studio').click();
    await page.locator('[data-testid=studio][data-ready=true]').waitFor({ timeout: 60000 });
    await page.getByText('Cầu này còn dùng số giả định, không phải thiết kế.').waitFor();
    await shot('4-xuong');
    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log(`PASS câu lệnh${phone ? ' trên điện thoại' : ''}: đọc câu, chọn tĩnh không và tuyến có chỗ ngoặt, dựng cầu 3D, mở được Xưởng.`);
  } catch (error) { await shot('loi'); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
