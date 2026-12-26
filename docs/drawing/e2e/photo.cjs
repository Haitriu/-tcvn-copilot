// Điện thoại: ảnh chụp nghiêng máy → chạm bốn góc giấy → nắn phẳng → dò nét, bán kính đúng theo tỉ lệ in trên bản vẽ.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const photo = path.resolve(__dirname, '../../../samples/drawing/anh_nghieng_gia.jpg');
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
  const sheet = page.getByTestId('page-sheet');
  /** Chạm theo vị trí 0..1 trên hình. */
  const tap = async (x, y) => {
    await sheet.evaluate((el, [u, v]) => {
      const frame = el.parentElement;
      frame.scrollTo(u * el.clientWidth - frame.clientWidth / 2, v * el.clientHeight - frame.clientHeight / 2);
    }, [x, y]);
    await sheet.scrollIntoViewIfNeeded();
    const box = await sheet.boundingBox();
    await sheet.click({ position: { x: x * box.width, y: y * box.height } });
  };
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Ảnh chụp nghiêng mẫu giả');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(photo);
    await page.getByRole('button', { name: 'Nắn phẳng', exact: false }).click();
    const flatten = page.getByTestId('straighten'), run = flatten.getByRole('button', { name: 'Nắn phẳng ảnh' });
    await sheet.locator('img').waitFor();
    await flatten.getByRole('button', { name: 'Phóng to hình' }).click();
    await flatten.getByRole('button', { name: 'Phóng to hình' }).click();
    // Bốn góc giấy trên ảnh 2400 × 1800, chạm không theo thứ tự.
    for (const [x, y] of [[1921, 1354], [105, 217], [335, 1548], [2238, 279]]) await tap(x / 2400, y / 1800);
    assert.equal(await run.isDisabled(), true, 'Chưa chọn khổ giấy thì chưa nắn');
    const paper = flatten.getByLabel('Khổ giấy'), way = flatten.getByLabel('Chiều giấy trên ảnh'), doubt = flatten.getByText('có vẻ rộng gấp', { exact: false });
    await paper.selectOption('A3');
    assert.equal(await way.inputValue(), 'ngang', 'Tự nhận ra giấy nằm ngang');
    assert.equal(await doubt.count(), 0);
    await way.selectOption('doc');
    await doubt.waitFor();
    assert.match(await doubt.innerText(), /rộng gấp 1,4\d? lần/, 'Tỉ lệ cạnh suy từ phối cảnh phải gần 1,41');
    await way.selectOption('ngang');
    await doubt.waitFor({ state: 'detached' });
    for (const name of ['Thu nhỏ hình', 'Bỏ điểm cuối', 'Nắn phẳng ảnh', 'Thôi, dùng ảnh gốc']) {
      const box = await flatten.getByRole('button', { name }).boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44, name + ' quá nhỏ: ' + JSON.stringify(box));
    }
    await flatten.getByRole('button', { name: 'Thu nhỏ hình' }).click();
    await flatten.getByRole('button', { name: 'Thu nhỏ hình' }).click();
    await flatten.scrollIntoViewIfNeeded();
    await shot('1-bon-goc');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Trang bị tràn ngang');
    await run.click();
    await page.getByTestId('straightened').getByText('420 × 297 mm', { exact: false }).waitFor();
    await sheet.locator('img').waitFor();
    // Hai đầu nét theo vị trí trên tờ giấy phẳng, cùng số với bản PDF gốc.
    await tap(0.0588, 0.6651);
    await tap(0.937, 0.2281);
    await page.getByRole('button', { name: 'Dò nét' }).click();
    const table = page.getByTestId('pdf-elements').locator('tbody tr');
    await table.nth(4).waitFor();
    await page.getByLabel('Tỉ lệ 1:').fill('2000');
    await page.getByRole('button', { name: 'Đọc lại' }).first().click();
    await page.getByText('bạn nhập', { exact: false }).first().waitFor();
    assert.equal(await table.count(), 5);
    const number = async (row, cell) => Number((await table.nth(row).locator('td').nth(cell).innerText()).replace('.', '').replace(',', '.'));
    const radii = [await number(1, 3), await number(3, 3)];
    console.log('Bán kính đọc từ ảnh nghiêng:', radii.join(' và '));
    assert.ok(Math.abs(radii[0] - 300) < 9 && Math.abs(radii[1] - 700) < 28, 'Bán kính phải gần 300 và 700: ' + radii);
    await sheet.scrollIntoViewIfNeeded();
    await shot('2-da-nan');
    // Quay lại ảnh gốc rồi nắn lại được.
    await page.getByRole('button', { name: 'Quay lại ảnh gốc' }).click();
    await page.getByRole('button', { name: 'Ảnh chụp nghiêng? Nắn phẳng' }).waitFor();
    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log('PASS ảnh nghiêng (điện thoại): nắn phẳng theo bốn góc giấy, đọc đúng bán kính theo tỉ lệ in trên bản vẽ.');
  } catch (error) { await shot('loi'); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
