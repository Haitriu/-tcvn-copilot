import assert from 'node:assert/strict';
import {pathToFileURL} from 'node:url';
import {createRequire} from 'node:module';

const require = createRequire(new URL('../../../e2e/package.json', import.meta.url));
const {chromium} = require('playwright');
const browser = await chromium.launch({headless: true, executablePath: process.env.E2E_CHROMIUM});
try {
  const page = await browser.newPage({viewport: {width: 390, height: 844}});
  await page.route(/^https?:/, route => route.abort());
  const url = new URL('index.html', pathToFileURL(import.meta.filename));
  const response = await page.goto(url.href);
  if (response) assert.ok(response.ok());
  const row = name => page.getByRole('button', {name, exact: true});
  const select = n => page.getByRole('checkbox', {name: 'Chọn ' + n, exact: true});
  const bulk = page.getByRole('button', {name: 'Xác nhận mô phỏng mục đã chọn'});
  assert.ok(await select('Cao độ điểm A').isDisabled());
  await row('Cao độ điểm A').focus();
  await page.keyboard.press('ArrowDown');
  assert.equal(await page.locator(':focus').textContent(), 'Chiều dài đoạn A');
  await page.getByRole('img', {name: 'Trích đoạn nguồn giả trang 2'}).waitFor();
  await page.getByRole("img", {name: "Trích đoạn nguồn giả trang 2"}).evaluate(image => image.decode());
  assert.ok(await select('Cao độ điểm A').isDisabled());
  await select('Chiều dài đoạn A').check();
  assert.ok(await select('Độ dốc đoạn B').isDisabled());
  await row('Cao độ điểm A').click();
  await select('Cao độ điểm A').check();
  await row('Độ dốc đoạn B').click();
  assert.ok(await page.getByText('Có hai giá trị khác nhau', {exact: false}).isVisible());
  assert.equal(await page.getByRole('img').count(), 2);
  assert.ok(await select('Độ dốc đoạn B').isDisabled());
  await row('Bề rộng đoạn B').click();
  assert.ok(await page.getByText('Không có đoạn nguồn', {exact: false}).isVisible());
  assert.ok(await select('Bề rộng đoạn B').isDisabled());
  await bulk.click();
  assert.equal(await page.getByRole('status').textContent(), 'Đã xác nhận mô phỏng: 2/4.');
  assert.ok(await bulk.isDisabled());
  await page.reload();
  assert.equal(await page.getByRole('status').textContent(), 'Đã xác nhận mô phỏng: 0/4.');
  assert.ok(await select('Cao độ điểm A').isDisabled());
  assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  console.log('G2-08A: nguồn, điều hướng bàn phím, chọn nhóm, chặn ca thiếu/mâu thuẫn, không lưu, bố cục 390 px: đạt.');
} finally {
  await browser.close();
}
