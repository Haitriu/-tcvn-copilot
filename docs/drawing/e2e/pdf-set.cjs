// Điện thoại: một tệp PDF gộp mặt cắt, trắc dọc, bình đồ → đọc cả ba → dựng 3D mà không gõ số nào.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const set = path.resolve(__dirname, '../../../samples/drawing/bo_ho_so_mau_gia.pdf');
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 390, height: 844 }, serviceWorkers: 'block' });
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
  const shot = async name => { if (out) await page.screenshot({ path: path.join(out, name + '.png') }); };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Bộ hồ sơ mẫu giả');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(set);
    await page.getByTestId('pdf-elements').locator('tbody tr').nth(4).waitFor();
    assert.equal(await page.getByLabel('Trang', { exact: true }).first().inputValue(), '3', 'Tự chọn trang bình đồ');
    const section = page.getByTestId('section-read'), profile = page.getByTestId('profile-read');
    const find = section.getByRole('button', { name: 'Tìm mặt cắt trong tệp này' });
    await find.scrollIntoViewIfNeeded();
    const box = await find.boundingBox();
    assert.ok(box.height >= 44, 'Nút quá thấp: ' + JSON.stringify(box));
    await shot('1-tim-trong-tep');
    await find.click();
    await section.getByRole('button', { name: 'Dùng mặt cắt này' }).click();
    const [real] = await Promise.all([page.waitForResponse(r => r.url().includes('/pdf-profile')),
      profile.getByRole('button', { name: 'Tìm trắc dọc trong tệp này' }).click()]);
    await profile.getByText('48 cọc', { exact: false }).waitFor();
    // Dòng cộng dồn không phải lý trình nên không so với nhãn Km.
    assert.equal(await profile.getByText('nhãn trên bình đồ', { exact: false }).count(), 0);
    // Giả lập trắc dọc ghi lý trình thật; bình đồ mẫu có nhãn bắt đầu từ Km0.
    const profileFound = await real.json(), readAgain = profile.getByRole('button', { name: 'Đọc lại' });
    const readAs = async start => {
      await page.route('**/pdf-profile*', route => route.fulfill({ json: { ...profileFound, source: 'chainage', start_chainage: start } }), { times: 1 });
      await readAgain.click();
    };
    await readAs(12340.5);
    const apart = profile.getByRole('alert').filter({ hasText: 'Trắc dọc bắt đầu từ Km12+340,5' });
    await apart.waitFor();
    assert.match(await apart.innerText(), /bắt đầu khoảng Km0\+0\d\d,\s+lệch chừng 12\.3\d\d m/);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Lời nhắc làm tràn ngang');
    await apart.scrollIntoViewIfNeeded();
    await shot('1-lech-ly-trinh');
    await readAs(5);
    await profile.getByText('Lý trình đầu khớp với nhãn', { exact: false }).waitFor();
    assert.equal(await apart.count(), 0);
    await profile.getByRole('button', { name: 'Dùng trắc dọc này' }).click();
    assert.equal(await page.getByLabel('Số làn mỗi chiều').inputValue(), '2');
    assert.equal(await page.getByLabel('Cao độ đỉnh 1').inputValue(), '5');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Trang bị tràn ngang');
    for (const [label, value] of [['1. Điểm đầu tuyến', '105.9, 20.6'], ['2. Hướng về cuối tuyến', '105.9071, 20.6024']]) {
      await page.getByLabel(label).fill(value);
      await page.getByLabel(label).press('Enter');
    }
    await page.getByTestId('pdf-missing').waitFor({ state: 'detached' });
    // Đổi tỉ lệ sau khi điền trắc dọc: cao độ cuối tuyến đã lấy theo chiều dài cũ nên phải dùng lại.
    const rescale = async value => {
      await page.getByLabel('Tỉ lệ 1:').fill(value);
      await page.getByRole('button', { name: 'Đọc lại' }).first().click();
      await page.getByTestId('pdf-elements').waitFor();
    };
    await rescale('1.900');
    await page.getByText('tỉ lệ 1:1.900', { exact: false }).waitFor();
    await page.getByTestId('pdf-missing').getByText('dùng lại trắc dọc', { exact: false }).waitFor();
    await profile.getByRole('button', { name: 'Dùng trắc dọc này' }).click();
    await page.getByTestId('pdf-missing').waitFor({ state: 'detached' });
    assert.equal(await page.getByLabel('Cao độ đỉnh 4').inputValue(), '7,49');
    await rescale('2.000');
    await page.getByTestId('pdf-missing').getByText('dùng lại trắc dọc', { exact: false }).waitFor();
    await profile.getByRole('button', { name: 'Dùng trắc dọc này' }).click();
    await page.getByTestId('pdf-missing').waitFor({ state: 'detached' });
    await page.getByLabel('Tôi đã đối chiếu', { exact: false }).check();
    const [sent] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/pdf-plan/confirm')), page.getByTestId('drawing-process').click()]);
    assert.equal(sent.status(), 201, await sent.text());
    await page.getByTestId('drawing-viewer').waitFor({ timeout: 30000 });
    await page.getByTestId('violation-row').filter({ hasText: 'H-RMIN' }).first().waitFor();
    await shot('2-3d');
    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log('PASS một tệp PDF (điện thoại): tự tìm bình đồ, trắc dọc, mặt cắt rồi dựng 3D, không phải gõ số.');
  } catch (error) { await shot('loi'); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
