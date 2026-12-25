// G5: tìm phương án, áp dụng thành phiên bản mới, chạy lại bộ luật thật, rồi quay lại bản cũ.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const root = path.resolve(__dirname, '../../..');
const out = process.env.E2E_OUT;

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? {executablePath:process.env.E2E_CHROMIUM} : {});
  try {
    const page = await browser.newPage({viewport:{width:1180,height:760}});
    await page.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
    page.setDefaultTimeout(20000);
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', {name:'Đăng nhập'}).click();
    await page.getByRole('button', {name:'Duyệt bản vẽ'}).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Thử phương án');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(path.join(root, 'samples/drawing/tuyen_mau.xml'));
    await page.getByText('Đã tải lên').waitFor();
    await page.getByTestId('drawing-process').click();
    const heading = page.getByText(/^Vi phạm \(\d+\)$/);
    await heading.waitFor({timeout:60000});
    const count = async () => Number((await heading.innerText()).match(/\d+/)[0]);
    const before = await count();
    // Máy kiểm không nối AI: nói rõ là chưa có, không hiện nút bấm vào sẽ lỗi.
    await page.getByTestId('violation-row').first().click();
    await page.getByText('Hệ thống chưa nối AI nên chưa có phần giải thích thêm.').waitFor();
    assert.equal(await page.getByTestId('ai-explain').count(), 0);
    const ids = async () => (await page.getByTestId('violation-row').allInnerTexts()).map(t => t.match(/[A-Z]-[A-Z]+/)[0]).sort();
    const original = await ids();

    await page.getByRole('tab', {name:'Phương án'}).click();
    // Cho dời đỉnh tuyến: giảm được nhiều hơn, nói rõ dời đâu và chưa xét gì. Mặc định tắt.
    const shift = page.getByLabel('Cho dời đỉnh tuyến');
    assert.equal(await shift.isChecked(), false);
    await shift.check();
    await page.getByLabel('Dời tối đa (m)').fill('900');
    await page.getByTestId('variants-search').click();
    await page.getByRole('alert').getByText('từ trên 0 đến 500 m').waitFor();
    await page.getByLabel('Dời tối đa (m)').fill('150');
    await page.getByTestId('variants-search').click();
    const result = page.getByTestId('variants-result');
    await result.getByText(/^đỉnh tuyến tại Km0\+800 về phía/).waitFor();
    const shifted = Number((await page.getByTestId('variant-count').innerText()).match(/→ (\d+) vi phạm/)[1]);
    for (const width of [390, 1180]) {
      await page.setViewportSize({width, height:760});
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Trang bị tràn ngang');
      if (out) { fs.mkdirSync(out, {recursive:true}); await shift.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, `doi-dinh-${width}.png`)}); }
    }
    await shift.uncheck();
    await page.getByTestId('variants-search').click();
    await result.getByText(/^đỉnh tuyến tại/).waitFor({state:'detached'});
    const summary = await page.getByTestId('variant-count').innerText();
    const [, from, to] = summary.match(/(\d+) → (\d+) vi phạm/).map(Number);
    assert.ok(to < from && shifted < to, `${summary}; dời đỉnh: ${shifted}`);
    await page.getByRole('img', {name:/So sánh trắc dọc/}).hover();
    await page.getByText(/Lý trình .* m → /).waitFor();
    if (out) { fs.mkdirSync(out, {recursive:true}); await page.screenshot({path:path.join(out, 'variants.png')}); }

    // Có khối lượng đào đắp để thấy cái giá của phương án, kèm giới hạn.
    const volumes = await page.getByTestId('variant-earthwork').innerText();
    assert.match(volumes, /Đào\s+[\d.]+ m³\s+[\d.]+ m³/);
    assert.match(volumes, /không dùng lập dự toán/);

    // Dải tóm tắt: nêu phát hiện và phần chưa làm, không có nhãn "đạt".
    const strip = page.getByTestId('review-summary');
    assert.match(await strip.innerText(), new RegExp(`${before} phát hiện`));
    assert.match(await strip.innerText(), /Cần đặt cầu lên bản đồ trước/);
    assert.doesNotMatch(await strip.innerText(), /(^|\s)đạt/i);

    // Áp dụng: số vi phạm sau khi chạy lại thật phải giảm đúng như phương án đã báo.
    await page.getByTestId('variant-apply').click();
    const list = page.getByTestId('revision-list');
    await list.getByText('phuong-an-1.json').waitFor({timeout:60000});
    await page.getByTestId('variants-result').waitFor({state:'detached', timeout:60000});
    await page.getByRole('tab', {name:'Kiểm tiêu chuẩn'}).click();
    assert.equal(before - await count(), from - to);

    await page.getByRole('tab', {name:'Phương án'}).click();
    await list.locator('li', {hasText:'tuyen_mau.xml'}).getByRole('button', {name:'Quay lại bản này'}).click();
    await list.locator('li', {hasText:'tuyen_mau.xml'}).getByText('đang dùng').waitFor();
    await page.getByRole('tab', {name:'Kiểm tiêu chuẩn'}).click();
    assert.deepEqual(await ids(), original);
    // Pháp lý: tra hiệu lực các tiêu chuẩn bộ luật đang dựa vào, không bao giờ báo "đạt".
    await page.getByRole('tab', {name:'Pháp lý'}).click();
    const legal = page.getByTestId('legal-panel');
    await legal.getByRole('row', {name:/QCVN 117:2024\/BGTVT/}).getByText('Chưa tra được').waitFor();
    await legal.getByText('Phần pháp lý chưa kiểm').waitFor();
    // Danh mục hồ sơ: lọc theo khai báo, đánh dấu còn nguyên sau khi tải lại trang dữ liệu.
    const dossier = page.getByTestId('dossier');
    await dossier.getByLabel(/Báo cáo phải lập/).selectOption('ktkt');
    await dossier.locator('[data-item=bcnckt]').waitFor({state:'detached'});
    await dossier.locator('[data-item=khao-sat]').getByRole('button', {name:'Đã có'}).click();
    await dossier.getByRole('button', {name:'Lưu đánh dấu'}).click();
    await dossier.getByText(/1 đã có, 0 chưa có/).waitFor();
    assert.match(await page.getByTestId('dossier-message').textContent(), /không phải kết luận hồ sơ hợp pháp/);
    if (out) await page.screenshot({path:path.join(out, 'phap-ly.png')});

    await strip.getByText('do hệ thống đề xuất').waitFor({state:'detached'});

    // Đường đô thị kiểm theo QCVN 07-4: có vi phạm của bộ luật đô thị, không lẫn luật cao tốc, không báo "đạt".
    await page.getByRole('button', {name:'Dự án mới'}).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Đường đô thị');
    await page.getByTestId('road-class').selectOption('do_thi');
    await page.getByText('Đường đô thị được kiểm theo QCVN 07-4:2023/BXD').waitFor();
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(path.join(root, 'samples/drawing/tuyen_mau.xml'));
    await page.getByText('Đã tải lên').waitFor();
    await page.getByTestId('drawing-process').click();
    await page.getByTestId('violation-row').first().waitFor({timeout:60000});
    const urban = await page.getByTestId('violation-row').allInnerTexts();
    assert.ok(urban.some(t => t.includes('V-GMAX-DT')) && !urban.some(t => /\bH-RMIN\b(?!-DT)/.test(t)), urban.join('\n'));
    assert.equal(await page.locator('.drawing-panel .msg.good').count(), 0);
    if (out) await page.screenshot({path:path.join(out, 'do-thi.png')});
    console.log(`PASS G5: ${from} → ${to} vi phạm, áp dụng, chạy lại khớp, quay lại bản cũ.`);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
