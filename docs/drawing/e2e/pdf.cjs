// Luồng: bình đồ PDF (mẫu giả) → người xác nhận → tuyến có cung tròn trên bản đồ → bảng vi phạm bán kính.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const sample = path.resolve(__dirname, '../../../samples/drawing/binh_do_mau_gia.pdf');
const scan = path.resolve(__dirname, '../../../samples/drawing/ban_quet_gia.jpg');
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
// PDF chỉ có một ảnh 1x1, giả lập bản quét. Bảng xref để trống, bộ đọc tự dựng lại.
const scanned = Buffer.from(`%PDF-1.4
1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj
2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj
3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 300 300]/Resources<</XObject<</I 4 0 R>>>>/Contents 5 0 R>>endobj
4 0 obj<</Type/XObject/Subtype/Image/Width 1/Height 1/ColorSpace/DeviceGray/BitsPerComponent 8/Length 1>>stream
A
endstream endobj
5 0 obj<</Length 29>>stream
q 200 0 0 200 50 50 cm /I Do Q
endstream endobj
trailer<</Root 1 0 R>>
%%EOF
`);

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
    await page.getByPlaceholder('Tên tuyến đường').fill('Bình đồ PDF mẫu giả');
    await page.getByTestId('drawing-new-project').click();

    // Thả PDF vào ô chọn tệp CAD thì tự chuyển sang chế độ PDF; bản quét thì nói rõ và hiện hình để chạm lên nét.
    await page.getByTestId('drawing-upload').setInputFiles({ name: 'ban-quet.pdf', mimeType: 'application/pdf', buffer: scanned });
    await page.getByTestId('pdf-no-vector').getByText('bản quét', { exact: false }).first().waitFor();
    await shot('1-ban-quet');
    await page.getByTestId('page-sheet').waitFor();
    assert.equal(await page.getByRole('button', { name: 'Dò nét' }).isDisabled(), true);
    await page.getByTestId('pdf-upload').setInputFiles(sample);

    const table = page.getByTestId('pdf-elements').locator('tbody tr');
    await table.nth(4).waitFor();
    assert.equal(await table.count(), 5);
    assert.match(await table.nth(1).innerText(), /Cung trái\s+183,26\s+300,0\s+300,0/);
    await page.getByText('đọc từ chữ trên bản vẽ', { exact: false }).first().waitFor();
    await shot('2-doc-pdf');

    // Đổi tỉ lệ phải đọc lại mới áp dụng: chiều dài giảm một nửa và nhãn bán kính báo lệch.
    await page.getByLabel('Tỉ lệ 1:').fill('1000');
    await page.getByTestId('pdf-missing').getByText('Đọc lại', { exact: false }).waitFor();
    await page.getByRole('button', { name: 'Đọc lại' }).click();
    await page.getByTestId('pdf-elements').getByText('-50,00%').first().waitFor();
    await page.getByLabel('Tỉ lệ 1:').fill('');
    await page.getByRole('button', { name: 'Đọc lại' }).click();
    await page.getByTestId('pdf-elements').getByText('183,26').waitFor();

    // Bấm hai điểm trên bản đồ, rồi nhập tọa độ chính xác để số liệu lặp lại được.
    const canvas = page.locator('.site-map canvas').first();
    await canvas.click({ position: { x: 300, y: 330 } });
    await page.getByLabel('2. Hướng về cuối tuyến').waitFor();
    await canvas.click({ position: { x: 420, y: 280 } });
    await page.getByTestId('pdf-distance').waitFor();
    assert.match(await page.getByLabel('1. Điểm đầu tuyến').inputValue(), /^105\.\d{7}, 20\.\d{7}$/);
    const pick = async (label, value) => { await page.getByLabel(label).fill(value); await page.getByLabel(label).press('Enter'); };
    await pick('1. Điểm đầu tuyến', '105.9, 20.6');
    await pick('2. Hướng về cuối tuyến', '105.9071, 20.6024');
    // Chờ tới khi điểm thứ hai được áp dụng; bị mất thì hết giờ và báo lỗi.
    await page.getByTestId('pdf-distance').locator('strong:first-of-type').filter({ hasText: /^78\d,\d m$/ }).first().waitFor();
    const distance = await page.getByTestId('pdf-distance').innerText();
    const [picked, drawn] = [...distance.matchAll(/([\d.]+,\d) m/g)].map(m => Number(m[1].replace('.', '').replace(',', '.')));
    assert.ok(Math.abs(drawn - 781) < 2, 'Khoảng cách theo bản vẽ không đổi theo điểm bấm: ' + distance);
    assert.ok(Math.abs(picked - 786) < 4, distance);
    await page.getByRole('button', { name: 'Phóng tới tuyến' }).click();

    // Thông số thiết kế để trống, chưa đủ thì chưa xác nhận được.
    const start = page.getByTestId('drawing-process');
    const confirm = page.getByLabel('Tôi đã đối chiếu', { exact: false });
    assert.equal(await page.getByLabel('Số làn mỗi chiều').inputValue(), '');
    assert.equal(await confirm.isDisabled(), true);
    await page.getByLabel('Số làn mỗi chiều').fill('2');
    await page.getByLabel('Bề rộng làn (m)').fill('3,75');
    // Đường một chiều: đổi nhãn, bỏ dải phân cách; bỏ dấu thì về như cũ.
    await page.getByLabel('Đường một chiều').check();
    assert.equal(await page.getByLabel('Tổng số làn').inputValue(), '2');
    assert.equal(await page.getByLabel('Dải phân cách (m)').count(), 0);
    await page.getByLabel('Đường một chiều').uncheck();
    await page.getByLabel('Dải phân cách (m)').waitFor();
    await page.getByLabel('Lề mỗi bên (m)').fill('99');
    await page.getByTestId('pdf-missing').filter({ hasText: 'Lề mỗi bên (m) từ 0 đến 10' }).waitFor();
    await page.getByLabel('Lề mỗi bên (m)').fill('2,5');
    await page.getByRole('button', { name: 'Thêm đỉnh trắc dọc' }).click();
    await page.getByLabel('Cao độ đỉnh 1').fill('4');
    await page.getByLabel('Lý trình đỉnh 2').fill('400');
    await page.getByLabel('Cao độ đỉnh 2').fill('8');
    await page.getByLabel('Chiều dài cong đứng đỉnh 2').fill('100');
    await page.getByLabel('Cao độ đỉnh 3').fill('5');
    await page.getByTestId('pdf-missing').waitFor({ state: 'detached' });
    assert.equal(await start.isDisabled(), true, 'Chưa tick xác nhận thì chưa chạy');
    await confirm.check();
    await page.getByRole('heading', { name: 'Đặt lên bản đồ' }).scrollIntoViewIfNeeded();
    await shot('3-dat-tuyen');
    await shot('3-toan-trang', true);

    const [sent] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/pdf-plan/confirm')), start.click()]);
    assert.equal(sent.status(), 201, await sent.text());
    const placed = (await sent.json()).placement;
    assert.ok(Math.abs(placed.drawn_distance_m - drawn) < 0.2 && Math.abs(placed.picked_distance_m - picked) < 0.5,
      'Xem trước phải khớp số máy chủ tính: ' + JSON.stringify(placed));
    await page.getByTestId('drawing-viewer').waitFor({ timeout: 30000 });
    const row = page.getByTestId('violation-row').filter({ hasText: 'H-RMIN' });
    await row.first().waitFor();
    assert.equal(await row.count(), 1, 'Chỉ cung R=300 nhỏ hơn ngưỡng demo, cung R=700 thì không');
    assert.match(await row.innerText(), /300/);
    await row.click();
    await shot('4-vi-pham');
    await page.getByText('Cảnh báo khác', { exact: false }).click();
    await page.getByText('Tuyến đọc từ PDF trang 1', { exact: false }).waitFor();
    await page.getByText('lề 2,5 m, không khai dải phân cách', { exact: false }).waitFor();

    // Ảnh quét trên điện thoại: chạm hai đầu nét, tỉ lệ suy từ hai điểm bản đồ, dựng được tuyến.
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin);
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Bản quét mẫu giả');
    await page.getByTestId('drawing-new-project').click();
    // Giữ câu trả lời đầu tiên lại: chạm lúc máy chủ còn đang đọc cũng phải được nhận.
    let release;
    const held = new Promise(done => { release = done; });
    await page.route(/\/pdf-plan(\?|$)/, async route => { await held; await route.continue(); }, { times: 1 });
    await page.getByTestId('drawing-upload').setInputFiles(scan);
    const sheet = page.getByTestId('page-sheet');
    await sheet.locator('img').waitFor();
    await page.getByRole('button', { name: 'Phóng to hình' }).click();
    // Vị trí tính theo ảnh gốc 2184 × 1569, cố ý lệch nét vài điểm ảnh.
    const tap = async (x, y) => {
      await sheet.evaluate((el, [u, v]) => {
        const frame = el.parentElement;
        frame.scrollTo(u * el.clientWidth - frame.clientWidth / 2, v * el.clientHeight - frame.clientHeight / 2);
      }, [x / 2184, y / 1569]);
      await sheet.scrollIntoViewIfNeeded();
      const box = await sheet.boundingBox();
      await sheet.click({ position: { x: x / 2184 * box.width, y: y / 1569 * box.height } });
    };
    await tap(146, 1009);
    await tap(2034, 400);
    await page.getByText('Đã chạm 2 điểm', { exact: false }).waitFor();
    release();
    for (const name of ['Thu nhỏ hình', 'Phóng to hình', 'Bỏ điểm cuối', 'Chạm lại', 'Dò nét']) {
      const box = await page.getByRole('button', { name }).boundingBox();
      assert.ok(box.width >= 44 && box.height >= 44, name + ' quá nhỏ: ' + JSON.stringify(box));
    }
    await page.getByRole('button', { name: 'Dò nét' }).click();
    await table.nth(4).waitFor();
    assert.equal(await table.count(), 5);
    await page.getByRole('button', { name: 'Thu nhỏ hình' }).click();
    await sheet.scrollIntoViewIfNeeded();
    await shot('5-quet-do-net');
    assert.equal(await sheet.evaluate(el => {
      const r = el.getBoundingClientRect(), top = document.elementFromPoint(r.left + r.width / 2, Math.min(r.bottom, innerHeight) - 10);
      return el.contains(top) && !document.querySelector('.site-map').contains(top) && getComputedStyle(document.querySelector('.site-work > div')).position;
    }), 'static', 'Bản đồ đè lên hình bản vẽ trên điện thoại');
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Trang bị tràn ngang');
    await pick('1. Điểm đầu tuyến', '105.9, 20.6');
    await pick('2. Hướng về cuối tuyến', '105.9071, 20.6024');
    await page.getByRole('button', { name: 'Tính tỉ lệ từ hai điểm này' }).click();
    await page.getByText('suy từ hai điểm trên bản đồ', { exact: false }).first().waitFor();
    await page.getByTestId('pdf-distance').getByText('không có gì để đối chiếu', { exact: false }).waitFor();
    // Khoảng cách đúng của mẫu là 781 m, hai điểm chọn cách nhau 786 m, nên R300 ra khoảng 302.
    assert.match(await table.nth(1).innerText(), /Cung trái\s+1[789]\d,\d+\s+30[0-4],\d/);
    assert.match(await table.nth(3).innerText(), /Cung phải\s+2[123]\d,\d+\s+(69|70|71)\d,\d/);
    await shot('6-quet-ti-le');
    // Chọn lại điểm sau khi tính tỉ lệ: không được giữ tỉ lệ cũ mà nói là tính từ hai điểm mới.
    await pick('2. Hướng về cuối tuyến', '105.9050, 20.6017');
    await page.getByTestId('pdf-distance').getByText('vẫn tính từ hai điểm cũ', { exact: false }).waitFor();
    await page.getByTestId('pdf-missing').getByText('bấm Tính lại tỉ lệ', { exact: false }).waitFor();
    await shot('6-quet-doi-diem');
    await pick('2. Hướng về cuối tuyến', '105.9071, 20.6024');
    await page.getByTestId('pdf-distance').getByText('không có gì để đối chiếu', { exact: false }).waitFor();
    // Mặt cắt đọc từ dãy kích thước: xem trước rồi mới điền.
    const cut = page.getByTestId('section-read');
    await cut.getByTestId('section-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/mat_cat_mau_gia.pdf'));
    await cut.getByText('rộng 24 m', { exact: false }).waitFor();
    assert.equal(await cut.locator('tbody tr').count(), 7);
    assert.equal(await page.getByLabel('Số làn mỗi chiều').inputValue(), '', 'Chưa bấm dùng thì chưa điền');
    await cut.scrollIntoViewIfNeeded();
    await shot('6-mat-cat');
    await cut.getByRole('button', { name: 'Dùng mặt cắt này' }).click();
    for (const [label, value] of [['Số làn mỗi chiều', '2'], ['Bề rộng làn (m)', '3,75'], ['Lề mỗi bên (m)', '3'], ['Dải phân cách (m)', '1,5']])
      assert.equal(await page.getByLabel(label, { exact: true }).inputValue(), value, label);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Trang bị tràn ngang');
    // Ảnh mặt cắt: máy có bộ đọc chữ thì ra cùng kết quả kèm lời nhắc, không có thì phải nói rõ.
    await cut.getByTestId('section-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/mat_cat_quet_gia.jpg'));
    const seen = cut.getByText('Số đọc từ bản quét có thể sai', { exact: false }), noReader = cut.getByText('chưa cài bộ đọc chữ', { exact: false });
    await seen.or(noReader).waitFor({ timeout: 60000 });
    if (await seen.count()) {
      await cut.getByText('rộng 24 m', { exact: false }).waitFor();
      assert.equal(await cut.getByRole('button', { name: 'Dùng mặt cắt này' }).count(), 1);
    } else console.log('Máy chưa cài Tesseract: chỉ kiểm lời báo');
    await cut.scrollIntoViewIfNeeded();
    await shot('6-mat-cat-quet');
    // Trắc dọc đọc từ bảng số trong PDF: xem trước rồi mới điền. Bản vẽ mẫu dài 803,17 m, tuyến ảnh dài hơn chút.
    const read = page.getByTestId('profile-read');
    await read.getByTestId('profile-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/binh_do_mau_gia.pdf'));
    await read.getByRole('alert').getByText('Không tìm thấy dòng', { exact: false }).waitFor();
    // Một cao độ ghi sai: báo đúng cọc, cho sửa ngay trong bảng thay vì nhập lại từ đầu.
    await read.getByTestId('profile-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/trac_doc_sai_so_gia.pdf'));
    await read.getByRole('alert').getByText('14.55 m ở cọc thứ 34', { exact: false }).waitFor();
    const stakes = read.getByTestId('stake-table'), wrong = stakes.getByLabel('Cao độ cọc 34', { exact: true });
    const fit = stakes.getByRole('button', { name: 'Tính lại trắc dọc' });
    assert.equal(await wrong.inputValue(), '14,55');
    const doubt = stakes.locator('.stake-hint');
    assert.equal(await doubt.count(), 1);
    assert.match(await doubt.innerText(), /Cọc 34: Cao độ này lệch hẳn/);
    // Chưa sửa mà tính lại: bảng giữ nguyên và vẫn chỉ đúng chỗ đó.
    await Promise.all([page.waitForResponse(r => r.url().endsWith('/profile-stakes') && r.status() === 422), fit.click()]);
    await read.getByRole('alert').waitFor();
    assert.equal(await doubt.count(), 1);
    assert.equal(await wrong.inputValue(), '14,55');
    const full = page.viewportSize();
    await page.setViewportSize({ width: 390, height: 844 });
    await stakes.getByRole('button', { name: 'Tới chỗ đáng ngờ' }).click();
    const noted = stakes.getByRole('button', { name: 'Đã xem gợi ý ở cọc 34' });
    assert.equal(await noted.evaluate(e => e === document.activeElement), true);
    assert.ok((await noted.boundingBox()).height >= 43.5);
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Gợi ý làm tràn ngang');
    await stakes.evaluate(e => e.scrollIntoView({ block: 'start' }));
    await shot('6-goi-y-coc');
    await page.setViewportSize(full);
    await wrong.fill('');
    assert.equal(await fit.isDisabled(), true);
    assert.equal(await doubt.count(), 0, 'Sửa số rồi thì gợi ý về số đó phải hết');
    const size = page.viewportSize();
    await page.setViewportSize({ width: 390, height: 844 });
    await stakes.getByRole('button', { name: 'Tới ô cần điền' }).click();
    assert.equal(await wrong.evaluate(e => e === document.activeElement), true);
    for (const box of [await wrong.boundingBox(), await fit.boundingBox(), await stakes.getByLabel('Bỏ cọc 34', { exact: true }).boundingBox()]) assert.ok(box.height >= 43.5 && box.width >= 43.5, JSON.stringify(box));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), true, 'Bảng cọc làm tràn ngang');
    await stakes.evaluate(e => e.scrollIntoView({ block: 'start' }));
    await shot('6-sua-coc');
    await wrong.fill('11,55');
    // Đổi tỉ lệ rồi đọc lại bình đồ khi đang sửa: bảng cọc và số đã sửa phải còn.
    const scaleBox = page.getByLabel('Tỉ lệ 1:'), scaleWas = await scaleBox.inputValue();
    for (const value of ['1999', scaleWas]) {
      await scaleBox.fill(value);
      const again = page.waitForResponse(r => r.url().includes('/pdf-plan') && r.request().method() === 'POST');
      await page.getByRole('button', { name: 'Đọc lại' }).first().click();
      await wrong.waitFor({ state: 'detached' });
      assert.equal((await again).status(), 200);
      await wrong.waitFor();
      assert.equal(await wrong.inputValue(), '11,55');
      assert.equal(await read.getByRole('alert').filter({ hasText: 'cọc thứ 34' }).count(), 1, 'Lý do từ chối phải còn');
    }
    // Bỏ một cọc giữa tuyến rồi thêm lại ở cuối bảng: khi tính phải về đúng thứ tự lý trình.
    const lost = [await stakes.getByLabel('Lý trình cọc 20', { exact: true }).inputValue(), await stakes.getByLabel('Cao độ cọc 20', { exact: true }).inputValue()];
    await stakes.getByLabel('Bỏ cọc 20', { exact: true }).click();
    await stakes.getByRole('button', { name: 'Thêm cọc' }).click();
    await stakes.getByLabel('Lý trình cọc 48', { exact: true }).fill(lost[0]);
    await stakes.getByLabel('Cao độ cọc 48', { exact: true }).fill(lost[1]);
    const [refit] = await Promise.all([page.waitForRequest(r => r.url().endsWith('/profile-stakes')), fit.click()]);
    assert.deepEqual(refit.postDataJSON().stakes[19], lost.map(v => Number(v.replace(',', '.'))));
    await read.getByText('Bảng đã sửa có', { exact: false }).waitFor();
    assert.equal(await read.locator('tbody tr').count(), 4);
    await page.setViewportSize(size);
    await read.getByTestId('profile-upload').setInputFiles(path.resolve(__dirname, '../../../samples/drawing/trac_doc_mau_gia.pdf'));
    await read.getByText('48 cọc', { exact: false }).waitFor();
    assert.equal(await page.getByLabel('Cao độ đỉnh 1').inputValue(), '', 'Chưa bấm dùng thì chưa điền');
    assert.match(await read.locator('tbody tr').nth(1).innerText(), /250\s+6,25\s+80\s+3\.20\d\s+bản vẽ: 3\.200/);
    await read.scrollIntoViewIfNeeded();
    await shot('6-trac-doc');
    const useProfile = read.getByRole('button', { name: 'Dùng trắc dọc này' });
    // Tỉ lệ suy từ bản đồ làm tuyến dài hơn trắc dọc: phải báo rõ, và nhập đúng tỉ lệ thì dùng được.
    assert.equal(await useProfile.isDisabled(), true);
    await read.getByText('không phủ hết tuyến', { exact: false }).waitFor();
    await page.getByLabel('Tỉ lệ 1:').fill('2000');
    await page.getByRole('button', { name: 'Đọc lại' }).first().click();
    await page.getByTestId('pdf-distance').getByText('Chênh', { exact: false }).waitFor();
    await useProfile.click();
    assert.equal(await page.getByLabel('Cao độ đỉnh 1').inputValue(), '5');
    assert.match(await page.getByLabel('Cao độ đỉnh 3').inputValue(), /^13,1[45]/);
    await page.getByTestId('pdf-missing').waitFor({ state: 'detached' });
    await confirm.check();
    const [scanned2] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/pdf-plan/confirm')), start.click()]);
    assert.equal(scanned2.status(), 201, await scanned2.text());
    assert.match(JSON.stringify(await scanned2.json()), /dò trên hình trang 1 theo 2 điểm/);
    await page.getByTestId('drawing-viewer').waitFor({ timeout: 30000 });
    await row.first().waitFor();
    await shot('7-quet-3d');
    assert.deepEqual(unexpected, []);
    assert.deepEqual(errors, []);
    console.log('PASS PDF: bản quét được báo rõ, đọc cung tròn, đặt hai điểm không co giãn, xác nhận rồi bắt đúng cung R=300; ảnh quét dò nét theo hai điểm chạm.');
  } catch (error) { await shot('loi', true); throw error; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exitCode = 1; });
