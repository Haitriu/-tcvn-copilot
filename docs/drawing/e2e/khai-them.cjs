// Luồng: LandXML chỉ có bình đồ → khai mặt cắt và trắc dọc → có thân đường 3D → tải lại vẫn thấy số đã khai.
const { chromium, devices } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const phone = !!process.env.E2E_PHONE;
const full = fs.readFileSync(path.join(__dirname, '../../../samples/drawing/tuyen_sach.xml'), 'utf8');
const section = ['left', 'right'].map(side => `<DesignCrossSectSurf name="Mặt đường" side="${side}">` +
  '<CrossSectPnt dataFormat="Slope Distance">-2 7.5</CrossSectPnt><CrossSectPnt dataFormat="Slope Distance">-4 2.5</CrossSectPnt></DesignCrossSectSurf>').join('');
const bare = full.replace(/<Profile[\s\S]*?<\/Profile>/, '').replace(/<Feature code="TypicalSection">[\s\S]*?<\/Feature>/g, '')
  .replace('</Alignment>', `<CrossSects><CrossSect sta="500">${section}</CrossSect></CrossSects></Alignment>`);
(async () => {
  assert.ok(!/<Profile|TypicalSection/.test(bare));
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ ...(phone ? devices['iPhone 13'] : { viewport: { width: 1440, height: 900 } }), serviceWorkers: 'block' });
  page.setDefaultTimeout(20000);
  const errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => new URL(route.request().url()).origin === origin ? route.continue() : route.abort());
  if (out) fs.mkdirSync(out, { recursive: true });
  const shot = async name => { if (out) await page.screenshot({ path: path.join(out, `${name}${phone ? '-dt' : ''}.png`) }); };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill(process.env.E2E_USER || 'admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Chỉ có bình đồ');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').waitFor({ state: 'attached' });
    await page.getByTestId('drawing-upload').setInputFiles({ name: 'binh_do.xml', mimeType: 'text/xml', buffer: Buffer.from(bare) });
    await page.getByTestId('drawing-process').click();

    const panel = page.getByTestId('supplement');
    await panel.waitFor({ timeout: 60000 });
    assert.match(await panel.locator('summary').innerText(), /chưa ghi đủ mặt cắt ngang và trắc dọc/);
    assert.match(await panel.getByTestId('drawn-section').innerText(), /lý trình 500 m[\s\S]*Mặt đường[\s\S]*0–7,5 m: -2%[\s\S]*7,5–10 m: -4%/);
    await panel.getByTestId('drawn-section').scrollIntoViewIfNeeded();
    await shot('mat-cat-trong-tep');
    const save = page.getByTestId('supplement-save');
    assert.equal(await save.isDisabled(), true);
    const fill = (label, value) => panel.getByLabel(label, { exact: true }).fill(value);
    await fill('Số làn mỗi chiều', '2');
    await fill('Bề rộng làn (m)', '3.75');
    await fill('Dốc ngang ra hai mép (%)', '2');
    // Từ 600 m mở thêm một làn. Dòng mới chép sẵn mặt cắt trước, người dùng chỉ sửa chỗ khác.
    await panel.getByRole('button', { name: 'Thêm chỗ đổi mặt cắt' }).click();
    await panel.getByText('Chỗ đổi mặt cắt 1: nhập lý trình.').waitFor();
    assert.equal(await panel.getByLabel('Bề rộng làn (m), chỗ đổi 1').inputValue(), '3.75');
    await fill('Từ lý trình (m), chỗ đổi 1', '99999');
    await panel.getByText('nằm ngoài tuyến dài').waitFor();
    await fill('Từ lý trình (m), chỗ đổi 1', '600');
    await fill('Số làn mỗi chiều, chỗ đổi 1', '3');
    await fill('Dài vuốt nối (m), chỗ đổi 1', '60');
    await panel.getByLabel('Hai bên khác nhau, chỗ đổi 1', { exact: true }).check();
    assert.equal(await panel.getByLabel('Số làn bên phải, chỗ đổi 1').inputValue(), '3');
    await fill('Số làn bên phải, chỗ đổi 1', '0');
    await panel.getByText('Chỗ đổi mặt cắt 1: Số làn bên phải từ 1 đến 10.').waitFor();
    await fill('Số làn bên phải, chỗ đổi 1', '2');
    await fill('Cao độ đầu (m)', '5');
    await panel.getByText('Nhập cao độ đầu và cuối tuyến.').waitFor();
    await fill('Cao độ cuối (m)', '9');
    await panel.getByLabel('Tôi đã đối chiếu').check();
    if (phone) {
      const size = await save.boundingBox();
      assert.ok(size.height >= 44, `nút cao ${size.height}`);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'tràn ngang');
    }
    await panel.getByRole('region', { name: 'Mặt cắt đổi theo đoạn' }).scrollIntoViewIfNeeded();
    await shot('doi-mat-cat');
    await panel.scrollIntoViewIfNeeded();
    await shot('khai-them');
    await save.click();

    await panel.getByText('Sửa mặt cắt ngang và trắc dọc đã khai').waitFor({ timeout: 60000 });
    await page.getByText(/Mặt cắt do người dùng khai/).first().waitFor({ state: 'attached' });
    await panel.locator('summary').click();
    assert.equal(await panel.getByLabel('Bề rộng làn (m)', { exact: true }).inputValue(), '3.75');
    assert.deepEqual([await panel.getByLabel('Từ lý trình (m), chỗ đổi 1').inputValue(), await panel.getByLabel('Số làn mỗi chiều, chỗ đổi 1').inputValue(),
      await panel.getByLabel('Dài vuốt nối (m), chỗ đổi 1').inputValue(),
      await panel.getByLabel('Số làn bên phải, chỗ đổi 1').inputValue()], ['600', '3', '60', '2']);
    assert.equal(await panel.getByLabel('Lề mỗi bên (m), trống nếu không rõ').inputValue(), ''); // không khai thì để trống
    assert.equal(await page.getByText('Thiếu trắc dọc hoặc mặt cắt ngang để dựng thân đường 3D.').count(), 0);
    await page.waitForTimeout(2500);
    await shot('da-khai');
    // Đổi sang đường một chiều: ẩn các phần chưa dùng chung được, lưu rồi mở lại vẫn đúng.
    await panel.getByLabel('Đường một chiều').check();
    assert.equal(await panel.getByLabel('Tổng số làn', { exact: true }).inputValue(), '2');
    assert.equal(await panel.getByRole('region', { name: 'Mặt cắt đổi theo đoạn' }).count() + await panel.getByLabel(/^Dải phân cách/).count()
      + await panel.getByLabel('Hai bên khác nhau').count(), 0);
    await fill('Tổng số làn', '3');
    await panel.getByLabel('Tôi đã đối chiếu').check();
    await panel.getByLabel('Đường một chiều').scrollIntoViewIfNeeded();
    await shot('mot-chieu');
    const [stored] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/supplement') && r.request().method() === 'POST'), save.click()]);
    assert.equal(stored.status(), 201, await stored.text());
    await page.getByText(/đường một chiều 3 làn rộng 3,75 m/).first().waitFor({ state: 'attached', timeout: 60000 });
    await panel.locator('summary').click();
    assert.ok(await panel.getByLabel('Đường một chiều').isChecked());
    assert.deepEqual(errors, []);
    console.log(`PASS khai thêm${phone ? ' (điện thoại)' : ''}: bản vẽ chỉ có bình đồ dựng được 3D sau khi khai.`);
  } catch (error) {
    await shot('loi');
    console.error('Lỗi trang:', errors);
    throw error;
  } finally { await browser.close(); }
})().catch(error => { console.error(error); process.exit(1); });
