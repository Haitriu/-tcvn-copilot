// Luồng: tạo dự án cao tốc → kiểm → đổi sang đường đô thị → tự kiểm lại → mở lại dự án mà kết quả đã hết hiệu lực.
const { chromium, devices } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const phone = !!process.env.E2E_PHONE;
const drawing = path.join(__dirname, '../../../samples/drawing/tuyen_sach.xml');
(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ ...(phone ? devices['iPhone 13'] : { viewport: { width: 1440, height: 900 } }), serviceWorkers: 'block' });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  if (out) fs.mkdirSync(out, { recursive: true });
  const shot = async name => { if (out) await page.screenshot({ path: path.join(out, `${name}${phone ? '-dt' : ''}.png`) }); };
  const panel = page.getByTestId('project-settings');
  const summary = panel.locator('summary');
  const checked = () => page.waitForResponse(r => r.url().endsWith('/coverage') && r.status() === 200, { timeout: 60000 }).then(r => r.json());
  const ids = coverage => coverage.outcomes.map(o => o.rule_id);
  try {
    await page.goto(origin);
    await page.locator('input').first().fill(process.env.E2E_USER || 'admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Sửa khai báo');
    await page.getByTestId('drawing-new-project').click();

    // Sửa trước khi tải bản vẽ: chỉ lưu, không kiểm.
    await summary.click();
    await panel.getByLabel('Địa hình').selectOption('doi');
    await page.getByTestId('settings-save').click();
    await page.getByText('Sửa thông tin đường: Đường cao tốc · 100 km/h · đồi').waitFor();
    await page.getByTestId('drawing-upload').setInputFiles(drawing);
    const [first] = await Promise.all([checked(), page.getByTestId('drawing-process').click()]);
    assert.ok(ids(first).includes('X-LANE'));

    // Đổi sang đô thị thì tự kiểm lại bằng bộ luật khác.
    await summary.click();
    const save = page.getByTestId('settings-save');
    assert.ok(await save.isDisabled(), 'chưa đổi gì thì không lưu');
    await panel.getByTestId('road-class').selectOption('do_thi');
    await panel.getByLabel('Tốc độ thiết kế').selectOption('80');
    await panel.getByTestId('street').selectOption('lien_khu_vuc');
    await panel.getByTestId('surface').selectOption('be_tong');
    if (phone) {
      const size = await save.boundingBox();
      assert.ok(size.height >= 44, `nút cao ${size.height}`);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'tràn ngang');
    }
    await panel.scrollIntoViewIfNeeded();
    await shot('sua');
    const [second] = await Promise.all([checked(), save.click()]);
    assert.ok(ids(second).includes('X-COUNT-DT') && !ids(second).includes('X-LANE'));
    await page.getByText('Đường đô thị · 80 km/h · đồi · Đường liên khu vực').waitFor();
    await page.waitForFunction(() => !document.querySelector('.drawing > [role=status]')?.textContent);
    await shot('da-sua');

    // Lưu được nhưng kiểm lại hỏng: báo rõ, rồi mở lại dự án thì tự kiểm.
    const broken = /\/process\?/;
    await page.route(broken, route => route.fulfill({ status: 503, json: { detail: 'Máy chủ bận.' } }));
    await summary.click();
    await panel.getByLabel('Tốc độ thiết kế').selectOption('60');
    await save.click();
    await page.getByText('Đã lưu khai báo mới nhưng chưa kiểm lại được. Kết quả bên dưới còn theo khai báo cũ. Máy chủ bận.').waitFor();
    await page.unroute(broken);
    await page.reload();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    const [third] = await Promise.all([checked(),
      page.locator('.recent-projects li', { hasText: 'Sửa khai báo' }).getByRole('button').first().click()]);
    assert.ok(ids(third).includes('X-COUNT-DT'));
    await page.getByText('Đường đô thị · 60 km/h · đồi · Đường liên khu vực').waitFor();
    assert.deepEqual(errors, []);
    console.log(`PASS sửa khai báo${phone ? ' (điện thoại)' : ''}: đổi loại đường thì kiểm lại bằng bộ luật mới.`);
  } catch (error) {
    await shot('loi');
    console.error('Lỗi trang:', errors);
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
