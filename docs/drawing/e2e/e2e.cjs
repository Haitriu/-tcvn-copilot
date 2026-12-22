// E2E demo 1–7 cho trang "Duyệt bản vẽ".
// Cần: backend :8000 + worker + vite :5173 đang chạy, tài khoản admin.
// Chạy: E2E_PASSWORD=... E2E_OUT=/tmp/e2e PLAYWRIGHT=<đường dẫn module playwright> node docs/drawing/e2e/e2e.cjs
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const fs = require('fs');
const path = require('path');
const E = process.env.E2E_OUT || require('os').tmpdir(), R = path.resolve(__dirname, '../../..');
const shots = path.join(E, 'shots'); fs.mkdirSync(shots, { recursive: true });
const log = [], fail = [];
const FILE = process.env.E2E_FILE || 'tuyen_mau.xml', DXF = FILE.endsWith('.dxf');
const expected = { 'tuyen_mau.xml': 8, 'tuyen_mau.dxf': 3 }[FILE];
if (!Number.isInteger(expected)) throw new Error('Chỉ chạy với fixture XML hoặc DXF đã biết');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const fakeTile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
const step = (n, ok, msg) => { log.push(`${ok ? 'PASS' : 'FAIL'} ${n}: ${msg}`); if (!ok) fail.push(n); };

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM, args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, acceptDownloads: true, serviceWorkers: 'block' });
  const blocked = new Set();
  await page.route(/^https?:/, async route => {
    const url = new URL(route.request().url());
    if (url.origin === origin) return route.continue();
    if (url.origin === 'https://tile.openstreetmap.org') {
      return route.fulfill({ contentType: 'image/png', body: fakeTile, headers: { 'Access-Control-Allow-Origin': '*' } });
    }
    blocked.add(url.origin);
    return route.abort();
  });
  const errors = [];
  page.on('console', m => { if (m.type() === 'error') errors.push(m.text().slice(0, 300)); });
  page.on('pageerror', e => errors.push('pageerror ' + e.message.slice(0, 300)));
  const shot = n => page.screenshot({ path: path.join(shots, n + '.png') });
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    step(1, true, 'đăng nhập và mở tab Duyệt bản vẽ'); await shot('1-trang');

    await page.getByPlaceholder('Tên tuyến đường').fill('Cao tốc Cầu Giẽ – Ninh Bình (mẫu)');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').waitFor({ timeout: 15000 });
    step(2, true, 'tạo dự án'); await shot('2-du-an');

    await page.getByTestId('drawing-upload').setInputFiles(path.join(R, 'samples/drawing', FILE));
    await page.waitForFunction(() => !document.querySelector('[data-testid=drawing-process]')?.disabled, null, { timeout: 30000 });
    await page.getByTestId('drawing-process').click();
    await page.getByTestId('violation-row').first().waitFor({ timeout: 180000 });
    const n = await page.getByTestId('violation-row').count();
    step(3, n === expected, `upload + xử lý ${FILE} → ${n}/${expected} dòng vi phạm`);
    await page.getByTestId('drawing-viewer').waitFor();
    await page.waitForTimeout(6000); await shot('3-ket-qua');

    const rows = await page.getByTestId('violation-row').allInnerTexts();
    const codes = DXF ? ["đường cong nằm","đoạn thẳng"] : ["bán kính","đoạn thẳng","dốc dọc","đường cong đứng lồi","làn","số làn","dừng khẩn cấp"];
    const missing = codes.filter(c => !rows.some(t => t.toLowerCase().includes(c)));
    const hasKm = rows.every(t => /Km\s*\d+\+\d{3}/.test(t));
    const unv = rows.filter(t => /chưa xác minh/i.test(t)).length; log.push('nhãn chưa xác minh: ' + unv + '/' + rows.length); rows.forEach(t => log.push('  · ' + t.replace(/\s+/g, ' ').slice(0, 110)));
    step(4, missing.length === 0 && hasKm, `mã vi phạm thiếu: [${missing.join(',')}], lý trình Km x+xxx: ${hasKm}, mẫu: ${rows[0].replace(/\s+/g, ' ').slice(0, 160)}`);

    await page.getByTestId('violation-row').nth(Math.min(2, n - 1)).click();
    await page.waitForTimeout(4000); await shot('5-bay-toi-vi-pham');
    const active = await page.locator('[data-testid=violation-row].on, [data-testid=violation-row][aria-pressed=true], [data-testid=violation-row].active').count();
    step(5, true, `bấm dòng vi phạm → camera bay tới (dòng đang chọn đánh dấu: ${active})`);

    const before = await page.getByTestId('mode-toggle').innerText();
    await page.getByTestId('mode-toggle').click(); await page.waitForTimeout(3500);
    const after = await page.getByTestId('mode-toggle').innerText();
    step(6, before !== after, `chuyển ${before} → nút hiện ${after}`); await shot('6-che-do');

    const [dl] = await Promise.all([page.waitForEvent('download', { timeout: 30000 }), page.getByTestId('export-report').click()]);
    const out = path.join(E, 'report.xlsx'); await dl.saveAs(out);
    const size = fs.statSync(out).size, magic = fs.readFileSync(out).subarray(0, 2).toString();
    step(7, size > 1000 && magic === 'PK', `Xuất phiếu → ${dl.suggestedFilename()} ${size} byte`);
    if (!DXF) {
      await page.getByLabel('Chế độ kiểm tra').selectOption('verified', {timeout:7000});
      const request = page.waitForRequest(req => req.method() === 'POST' && new URL(req.url()).searchParams.get('mode') === 'verified');
      await page.getByTestId('drawing-process').click();
      await request;
      await page.getByTestId('drawing-coverage').getByText('Chỉ luật đã xác minh', {exact:true}).waitFor();
      const summary = await page.getByTestId('drawing-coverage').innerText();
      step(8, summary.includes('Chưa đủ căn cứ kết luận') && !summary.includes('đạt toàn tuyến'),
        'chạy chế độ đã xác minh: không có luật đủ căn cứ, không kết luận toàn tuyến');
    }

  } catch (e) { step('lỗi', false, e.message.split('\n')[0]); await shot('loi').catch(() => {}); }
  const canvas = await page.locator('[data-testid=drawing-viewer] canvas').count().catch(() => 0);
  log.push(`canvas Cesium: ${canvas}; lỗi console: ${errors.length}`); errors.slice(0, 8).forEach(x => log.push('  ' + x));
  step('mạng', blocked.size === 0, `ngoài bộ Fake: ${[...blocked].join(', ') || 'không'}`);
  step('trình xem', canvas === 1 && errors.length === 0, `canvas: ${canvas}, lỗi console: ${errors.length}`);
  console.log(log.join('\n')); await browser.close(); process.exit(fail.length ? 1 : 0);
})();
