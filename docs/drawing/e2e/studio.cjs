// Xưởng 3D trên trình duyệt: mở, chọn, sửa, kéo, sửa bằng lời, cắt, đo, chịu tải, dựng, lái, xuất tệp, lưu; máy bàn và khung 390 px.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const base = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT || '/tmp/studio';
const password = process.env.E2E_PASSWORD;
const phone = process.env.STUDIO_PHONE === '1';
fs.mkdirSync(out, { recursive: true });

(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.E2E_CHROMIUM || undefined,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'],
  });
  const page = await browser.newPage({ viewport: phone ? { width: 390, height: 844 } : { width: 1360, height: 850 }, hasTouch: phone, acceptDownloads: true });
  const errors = [];
  page.on('pageerror', e => errors.push(e.message));
  await page.route('https://tile.openstreetmap.org/**', r => r.abort());
  const shot = name => page.screenshot({ path: path.join(out, `${phone ? 'dien-thoai' : 'may-ban'}-${name}.png`) });
  try {
    await page.goto(base);
    await page.locator('input').first().fill(process.env.E2E_USERNAME || 'admin');
    await page.locator('input[type=password]').fill(password);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).first().click();
    if (phone) { // Tuyến hẹp một làn mỗi chiều và chưa có cầu: cầu mẫu phải tự vừa bề rộng.
      await page.route('**/sketch', r => r.continue({ postData: JSON.stringify({ ...r.request().postDataJSON(), lanes: 1 }) }));
      await page.route('**/infra/bridge', r => r.request().method() === 'POST' ? r.fulfill({ json: {} }) : r.continue());
      await page.getByTestId('sample-flyover').click();
      await page.getByTestId('open-studio').click({ timeout: 60000 });
      await page.getByRole('button', { name: 'Bắt đầu từ cầu mẫu' }).click({ timeout: 15000 });
      await page.locator('[data-testid=studio][data-ready=true]').waitFor({ timeout: 30000 });
      await page.getByText('còn dùng số giả định', { exact: false }).first().waitFor();
      assert.equal(await page.locator('.studio-status .msg').count(), 0, 'Cầu mẫu dựng được trên tuyến hẹp');
      await shot('0-cau-mau-tuyen-hep');
      page.once('dialog', d => d.accept());
      await page.getByRole('button', { name: 'Đóng xưởng 3D' }).click();
      await page.unroute('**/sketch'); await page.unroute('**/infra/bridge');
      await page.getByRole('button', { name: 'Dự án mới' }).click();
    }
    await page.getByTestId('sample-flyover').click();
    await page.getByTestId('open-studio').waitFor({ timeout: 60000 });
    await page.getByTestId('open-studio').click();
    const studio = page.getByTestId('studio');
    const ready = () => page.locator('[data-testid=studio][data-ready=true]').waitFor({ timeout: 30000 });
    await ready();
    const stats = () => page.evaluate(() => window.studio.stats());
    const settle = () => page.waitForTimeout(500);
    const tab = name => studio.getByRole('tab', { name, exact: true }).click();
    const button = name => studio.getByRole('button', { name, exact: true });
    const input = name => studio.getByLabel(name, { exact: true });
    // Đợi hình dựng xong theo biểu mẫu mới.
    const redraw = async action => {
      const reply = page.waitForResponse(r => r.url().endsWith('/infra/bridge/preview') && r.ok());
      await action(); await reply; await settle();
    };
    // Số tam giác lấy từ khung đã vẽ, mà khung đầu tiên đến sau khi dữ liệu về: máy chậm thì phải đợi.
    await page.waitForFunction(() => window.studio.stats().triangles > 5000, null, { timeout: 15000 });
    assert.equal((await stats()).handles, 6, '5 nhịp có 6 mép kéo được');
    await shot('1-mo');

    // Chạm giữa hình phải trúng một bộ phận; chọn nhịp 3 rồi đổi chiều dài.
    await button('Nhịp 3').click();
    await redraw(() => input('Chiều dài nhịp (m)').fill('52,5'));
    assert.equal((await stats()).handles, 7, 'Nhịp đang chọn có thêm tay nắm chiều cao');
    await redraw(() => button('Hoàn tác').click());
    assert.equal(await input('Chiều dài nhịp (m)').inputValue(), '50');
    await redraw(() => button('Dầm chữ I').click());
    await input('Số dầm').waitFor();
    await shot('2-dam-chu-i');
    await redraw(() => button('Hoàn tác').click());
    // Số không dựng được: giữ hình cũ, nói lý do, hoàn tác là xong.
    await input('Chiều cao dầm (m)').fill('0,3');
    await studio.getByRole('alert').getByText('Hình đang hiện là bản trước đó', { exact: false }).waitFor();
    assert.equal(await button('Lưu').isEnabled(), false);
    await redraw(() => button('Hoàn tác').click());
    await button('Về toàn cầu').click();

    // Kéo mép giữa nhịp 2 và nhịp 3 dọc theo cầu, hai lần liền: mỗi lần kéo là một lần hoàn tác.
    await settle();
    const pull = async () => {
      const [from, to] = await page.evaluate(() => [2, 3].map(i => window.studio.handlePoint(i)));
      await page.mouse.move(...from); await page.mouse.down();
      await page.mouse.move(from[0] + (to[0] - from[0]) * .1, from[1] + (to[1] - from[1]) * .1, { steps: 4 });
      await redraw(() => page.mouse.up());
    };
    const length = async () => Number((await input('Chiều dài nhịp (m)').inputValue()).replace(',', '.'));
    await pull();
    await button('Nhịp 3').click();
    const dragged = await length();
    assert.ok(dragged > 38 && dragged < 48, `Kéo mép làm nhịp 3 ngắn lại, đang là ${dragged}`);
    await pull();
    assert.ok(await length() < dragged - 1);
    await redraw(() => button('Hoàn tác').click());
    assert.equal(await length(), dragged);
    await redraw(() => button('Hoàn tác').click());
    assert.equal(await input('Chiều dài nhịp (m)').inputValue(), '50', 'Một lần kéo là một lần hoàn tác');
    await input('Chiều dài nhịp (m)').fill('1.250');
    await studio.getByText('Gõ 1250 hoặc 1,250', { exact: false }).waitFor();
    await input('Chiều dài nhịp (m)').blur();
    assert.equal(await length(), 50, 'Số viết mập mờ thì hỏi lại, không đoán');

    // Sửa bằng lời, không cần AI.
    await input('Sửa cầu bằng lời').fill('nhịp 3 dài 48 m, lan can cao 1 m');
    await redraw(() => studio.locator('.studio-words button.p').click());
    const answer = await studio.getByTestId('studio-answer').innerText();
    assert.match(answer, /Chiều dài nhịp 3: 50 m → 48 m/); assert.match(answer, /lan can: 0,8 m → 1 m/);
    await shot('3-bang-loi');
    await studio.getByTestId('studio-answer').getByRole('button', { name: 'Đóng' }).click();
    await input('Sửa cầu bằng lời').fill('làm cho đẹp');
    await studio.locator('.studio-words button.p').click();
    await studio.getByText('Chưa hiểu', { exact: false }).waitFor();
    await studio.getByTestId('studio-answer').getByRole('button', { name: 'Đóng' }).click();

    // Xem: cắt, tách rời, ẩn, đo.
    await tab('Xem');
    await button('Ngang').click(); await page.waitForTimeout(1100);
    assert.equal((await stats()).clips, 1);
    await shot('4-cat-ngang');
    await button('Dọc').click(); await page.waitForTimeout(1100);
    await shot('4b-cat-doc');
    await button('Không').click();
    await input('Tách rời các bộ phận').or(studio.locator('.studio-range', { hasText: 'Tách rời' }).locator('input')).first().fill('0.7');
    await button('Toàn cảnh').click(); await page.waitForTimeout(1100);
    await shot('5-tach-roi');
    await studio.locator('.studio-range', { hasText: 'Tách rời' }).locator('input').fill('0');
    const before = (await stats()).visible;
    await button('Hiện hoặc ẩn Cọc').click(); await settle();
    assert.equal((await stats()).visible, before - 6);
    await button('Hiện lại tất cả').click();
    await button('Toàn cảnh').click(); await page.waitForTimeout(1100);
    await studio.getByLabel('Bật thước đo').check();
    const ends = await page.evaluate(() => { const c = document.querySelector('.studio-canvas canvas').getBoundingClientRect(); return [c.left, c.top, c.width, c.height]; });
    const target = await page.evaluate(() => { // hai điểm chắc chắn nằm trên cầu
      const found = []; const [c] = document.querySelectorAll('.studio-canvas canvas'); const r = c.getBoundingClientRect();
      for (let i = 2; i < 38 && found.length < 2; i++) for (let j = 4; j < 36; j++) {
        const x = r.left + r.width * i / 40, y = r.top + r.height * j / 40;
        if (window.studio.hit({ clientX: x, clientY: y }) && (!found.length || x - found[0][0] > r.width * .3)) { found.push([x, y]); break; }
      }
      return found;
    });
    assert.equal(target.length, 2, `Tìm được hai điểm trên cầu trong khung ${ends}`);
    for (const p of target) { await page.mouse.click(...p); await page.waitForTimeout(150); }
    assert.match(await studio.getByTestId('studio-measure').innerText(), /^Dài [\d.,]+ m · ngang/);
    await shot('6-do');
    await studio.getByLabel('Bật thước đo').uncheck();

    // Thấy móng: nhìn ngang thì cọc dưới đất phải hiện ra thật trên hình.
    const pixels = () => page.evaluate(async () => {
      const image = await createImageBitmap(await window.studio.picture()), c = document.createElement('canvas');
      c.width = 300; c.height = Math.round(300 * image.height / image.width);
      const pen = c.getContext('2d'); pen.drawImage(image, 0, 0, c.width, c.height);
      return [...pen.getImageData(0, 0, c.width, c.height).data];
    });
    await studio.getByRole('button', { name: 'Phải', exact: false }).first().click({ force: true }); await page.waitForTimeout(1100);
    const solid = await pixels();
    await button('Thấy móng').click(); await settle();
    const seen = await pixels(), changed = solid.filter((v, i) => Math.abs(v - seen[i]) > 12).length / solid.length;
    assert.ok(changed > .05, `Nền phải trong đi, mới đổi ${(changed * 100).toFixed(1)}% điểm ảnh`);
    await shot('6b-thay-mong');
    await button('Bản đồ').click();

    // Chịu tải: chưa nhập thì không có số, bấm điền giả định thì nói rõ là giả định.
    await tab('Chịu tải');
    assert.equal(await studio.getByTestId('studio-strength').count(), 0);
    await button('Điền số giả định').click();
    await studio.getByTestId('studio-strength').waitFor({ timeout: 15000 });
    await studio.getByText('số giả định để thử', { exact: false }).waitFor();
    assert.equal(await studio.getByTestId('studio-strength').locator('tbody tr').count(), 5);
    await settle(); await shot('7-chiu-tai');

    // Trình tự dựng và lái thử.
    await tab('Dựng & lái');
    await input('Bước thi công').fill('3'); await settle();
    assert.equal(await studio.getByTestId('studio-step').innerText(), 'Dựng thân trụ và mố');
    await input('Bước thi công').fill('6'); await settle();
    await shot('8-dang-dung');
    await button('Bắt đầu lái').click(); await page.waitForTimeout(1500);
    await shot('9-lai-thu');
    await button('Trong xe').click(); await page.waitForTimeout(500);
    await button('Dừng lái').click(); await settle();

    // Tệp và khối lượng.
    await tab('Khối lượng & tệp');
    assert.ok(await studio.getByTestId('studio-quantities').locator('tbody tr').count() >= 8);
    // Chi phí: không có đơn giá sẵn, tổng đúng bằng thể tích nhân đơn giá, sửa cầu thì tổng đổi theo.
    await studio.getByText('Chi phí sơ bộ', { exact: true }).click();
    const cost = studio.getByTestId('studio-cost'), rate = name => studio.getByLabel(name + ' (đồng/m³)');
    for (const name of ['Kết cấu nhịp', 'Trụ, mố, bệ móng', 'Cọc', 'Lan can', 'Khối đắp cầu dẫn']) assert.equal(await rate(name).inputValue(), '');
    assert.equal(await cost.count(), 0);
    await rate('Kết cấu nhịp').fill('1.0x');
    await studio.getByRole('alert').getByText('Đơn giá phải là số không âm', { exact: false }).waitFor();
    await rate('Kết cấu nhịp').fill('10000000'); await rate('Kết cấu nhịp').blur();
    assert.equal(await rate('Kết cấu nhịp').inputValue(), '10.000.000');
    const cells = async (table, name) => Number((await table.locator('tr').filter({ hasText: name }).locator('td').last().innerText()).replace(/\./g, '').replace(',', '.').match(/[\d.]+/)[0]);
    const deck = await cells(studio.getByTestId('studio-quantities'), 'Kết cấu nhịp');
    const billions = async () => { const t = await studio.getByTestId('studio-cost-total').innerText(); assert.match(t, / tỷ đồng$/); return Number(t.replace(/[^\d,]/g, '').replace(',', '.')); };
    const first = await billions();
    assert.ok(Math.abs(first - deck / 100) < .01 * first, `${first} tỷ khác ${deck} m³ × 10 triệu`);
    assert.match(await studio.getByTestId('studio-cost-change').innerText(), /lúc mở xưởng|vừa đặt/);
    await cost.getByText('Chưa tính trụ, mố, bệ móng', { exact: false }).waitFor();
    await button('Lấy bản này làm mốc so sánh').click();
    assert.equal(await studio.getByTestId('studio-cost-change').innerText(), 'So với bản vừa đặt làm mốc: không đổi.');
    await tab('Sửa');
    if (await button('Về toàn cầu').count()) await button('Về toàn cầu').click();
    await button('Nhịp 3').click();
    await redraw(() => input('Chiều dài nhịp (m)').fill('40'));
    await tab('Khối lượng & tệp');
    assert.match(await studio.getByTestId('studio-cost-change').innerText(), /^So với bản vừa đặt làm mốc: giảm [\d.,]+ (tỷ|triệu) đồng\.$/);
    assert.ok(await billions() < first);
    await redraw(() => button('Hoàn tác').click());
    assert.equal(await billions(), first);
    await rate('Trụ, mố, bệ móng').fill('5.000.000');
    assert.ok(await billions() > first);
    await cost.scrollIntoViewIfNeeded();
    await shot('10-chi-phi');
    // Tìm cách chia nhịp: cần đơn giá cọc, xếp từ rẻ tới đắt, dùng một cách thì tổng ở bảng chi phí đúng bằng số đã báo.
    await studio.getByText('Tìm cách chia nhịp rẻ hơn', { exact: true }).click();
    await studio.getByText('Cần đơn giá của cọc để xếp hạng.', { exact: true }).waitFor();
    assert.equal(await button('Tìm cách chia nhịp').isEnabled(), false);
    await rate('Cọc').fill('6.000.000');
    await input('Bề rộng không đặt trụ (m)').fill('24');
    const spansReply = page.waitForResponse(r => r.url().endsWith('/infra/bridge/spans') && r.ok());
    await button('Tìm cách chia nhịp').click();
    const layouts = await (await spansReply).json();
    const reach = o => o.spans.reduce((t, v) => t + v, 0);
    assert.ok(layouts.options.length > 3 && layouts.options.every(o => Math.abs(reach(o) - reach(layouts.current)) < 1e-6));
    const list = studio.getByTestId('span-options'), option = list.getByTestId('span-option');
    await option.first().waitFor();
    const value = text => { const m = text.match(/([\d.,]+) (tỷ|triệu) đồng/); return Number(m[1].replace(/\./g, '').replace(',', '.')) * (m[2] === 'tỷ' ? 1e9 : 1e6); };
    const price = o => o.volumes.deck * 1e7 + o.volumes.body * 5e6 + o.volumes.pile * 6e6;
    const wanted = layouts.options.map(price).sort((x, y) => x - y), told = (await option.allInnerTexts()).map(value);
    told.forEach((v, i) => assert.ok(Math.abs(v - wanted[i]) < .001 * wanted[i], `${v} khác ${wanted[i]}`));
    await list.scrollIntoViewIfNeeded(); await shot('11-chia-nhip');
    await redraw(() => option.nth(1).getByRole('button').click());
    assert.ok(Math.abs(value(await studio.getByTestId('studio-cost-total').innerText()) - told[1]) < .001 * told[1], 'Cầu dựng lại phải đúng chi phí đã báo');
    assert.equal(await list.getByText('Hãy tìm lại', { exact: false }).count(), 0);
    await redraw(() => button('Hoàn tác').click());
    await input('Bề rộng không đặt trụ (m)').fill('30');
    await list.getByText('Hãy tìm lại', { exact: false }).waitFor();
    assert.equal(await option.first().getByRole('button').isEnabled(), false);
    // Cho đắp cao hơn thì có thêm cầu ngắn hơn, hai đầu cầu dẫn đứng yên.
    await input('Bề rộng không đặt trụ (m)').fill('24');
    await input('Đắp cao tối đa ở đầu cầu (m)').fill('6');
    await studio.getByText('Cần đơn giá của khối đắp cầu dẫn', { exact: false }).waitFor();
    await rate('Khối đắp cầu dẫn').fill('100.000');
    const shortReply = page.waitForResponse(r => r.url().endsWith('/infra/bridge/spans') && r.ok());
    await button('Tìm cách chia nhịp').click();
    const shorter = await (await shortReply).json();
    assert.ok(shorter.options.some(o => reach(o) < reach(shorter.current) - 5 && o.wall_m <= 6));
    const row = option.filter({ hasText: 'cầu dài' }).first(); await row.waitFor();
    const said = value(await row.innerText()), metres = Number((await row.innerText()).match(/cầu dài ([\d,]+) m/)[1].replace(',', '.'));
    assert.ok(metres < reach(shorter.current));
    await list.scrollIntoViewIfNeeded(); await shot('12-cau-ngan-hon');
    await redraw(() => row.getByRole('button').click());
    assert.ok(Math.abs(value(await studio.getByTestId('studio-cost-total').innerText()) - said) < .001 * said, 'Cầu ngắn hơn phải đúng chi phí đã báo');
    await redraw(() => button('Hoàn tác').click());
    // Mức đắp thấp hơn hiện tại thì cầu phải dài ra, không đưa lại chiều dài cũ.
    const lower = Math.round((shorter.current.wall_m - .5) * 10) / 10;
    await input('Đắp cao tối đa ở đầu cầu (m)').fill(String(lower));
    const longReply = page.waitForResponse(r => r.url().endsWith('/infra/bridge/spans') && r.ok());
    await button('Tìm cách chia nhịp').click();
    const longer = await (await longReply).json();
    assert.ok(longer.options.length && longer.options.every(o => reach(o) > reach(longer.current) && o.wall_m <= lower + .01));
    await list.getByText('cầu được kéo dài ra', { exact: false }).waitFor();
    assert.equal(await option.filter({ hasText: 'cầu dài' }).count(), await option.count());
    const longRow = option.first(), longSaid = value(await longRow.innerText());
    await list.scrollIntoViewIfNeeded(); await shot('12-cau-dai-hon');
    await redraw(() => longRow.getByRole('button').click());
    assert.ok(Math.abs(value(await studio.getByTestId('studio-cost-total').innerText()) - longSaid) < .001 * longSaid, 'Cầu dài hơn phải đúng chi phí đã báo');
    await redraw(() => button('Hoàn tác').click());
    let stepFile;
    for (const [name, file, head] of [['STL để in 3D', 'cau-1-200.stl', null], ['3MF để in 3D', 'cau-1-200.3mf', 'PK'], ['STEP mở bằng CAD', 'cau.step', 'ISO-10303-21;'], ['Ảnh góc nhìn này', 'cau.png', '\x89PNG']]) {
      const [saved] = await Promise.all([page.waitForEvent('download'), button(name).click()]);
      assert.equal(saved.suggestedFilename(), file);
      const data = fs.readFileSync(await saved.path());
      assert.ok(data.length > 5000 && (!head || data.toString('latin1').startsWith(head)), name);
      if (file.endsWith('.step')) stepFile = data;
      if (file.endsWith('.stl')) await studio.getByTestId('studio-reference').setInputFiles({ name: 'mo-hinh.stl', mimeType: 'model/stl', buffer: data });
    }
    // Tệp STL 1:200 vừa tải được mở lại làm mô hình tham chiếu: đơn vị mm nên dài dưới 2 m.
    assert.match(await studio.getByTestId('studio-reference-size').innerText(), /mo-hinh\.stl · [01],\d+ × [01],\d+ × [01](,\d+)? m/);
    await button('Bỏ mô hình này').click();

    // STEP: hộp 12 × 3 × 2 m vẽ bằng mm tại tọa độ hàng nghìn km, rồi chính tệp cầu vừa tải. Tệp hỏng thì báo lỗi, đang đọc thì dừng được.
    const step = async file => { await studio.getByTestId('studio-reference').setInputFiles(file); };
    const size = studio.getByTestId('studio-reference-size');
    await step(path.join(__dirname, 'hop-12x3x2.step'));
    await size.getByText('· 12 × 3 × 2 m · 1 khối', { exact: false }).waitFor({ timeout: 30000 });
    assert.equal(await studio.getByText('Đơn vị trong tệp').count(), 0, 'STEP tự mang đơn vị');
    await step({ name: 'hong.step', mimeType: 'model/step', buffer: Buffer.from('khong phai STEP') });
    await studio.getByRole('alert').getByText('Không đọc được tệp STEP này', { exact: false }).waitFor({ timeout: 30000 });
    await step({ name: 'cau.step', mimeType: 'model/step', buffer: stepFile });
    await button('Dừng đọc').click();
    await studio.getByText('Đang đọc cau.step', { exact: false }).waitFor({ state: 'detached' });
    assert.match(await size.innerText(), /hop-12x3x2/, 'Dừng thì giữ mô hình cũ');
    await step({ name: 'cau.step', mimeType: 'model/step', buffer: stepFile });
    await size.getByText('cau.step', { exact: false }).waitFor({ timeout: 60000 });
    const [, long, , solids] = (await size.innerText()).match(/· ([\d.,]+) × ([\d.,]+) × [\d.,]+ m · ([\d.]+) khối/);
    assert.ok(Number(long.replace(',', '.')) > 100 && Number(solids) > 20, `Cầu đọc lại từ STEP: ${long} m, ${solids} khối`);
    await page.waitForTimeout(900);
    await shot('10-mo-step');
    await button('Bỏ mô hình này').click();

    // Lưu, đóng, mở lại thấy đúng bản đã lưu và biểu mẫu ngoài trang cũng theo.
    // Lần đầu mất mạng: báo lỗi nhưng vẫn bấm Lưu lại được.
    await page.route('**/infra/bridge', r => r.request().method() === 'POST' ? r.abort() : r.continue());
    await button('Lưu').click();
    await studio.getByRole('alert').getByText('Không kết nối được máy chủ', { exact: false }).waitFor();
    await page.unroute('**/infra/bridge');
    await button('Lưu').click();
    await studio.getByText('Đã lưu.', { exact: false }).waitFor({ timeout: 20000 });
    if (phone) {
      const wide = await page.evaluate(() => document.querySelector('.studio').scrollWidth);
      assert.ok(wide <= 390, `Không tràn ngang: ${wide}`);
      for (const name of ['Sửa', 'Xem', 'Chịu tải', 'Dựng & lái', 'Khối lượng & tệp']) {
        await tab(name); await settle();
        const small = await page.evaluate(() => [...document.querySelectorAll('.studio button, .studio summary')].filter(e => {
          const r = e.getBoundingClientRect();
          return r.width && !e.closest('.studio-cube') && (r.height < 43.5 || r.width < 40);
        }).map(e => e.textContent));
        assert.deepEqual(small, [], 'Nút đủ to để chạm ở thẻ ' + name);
      }
    }
    await button('Đóng xưởng 3D').click();
    await studio.waitFor({ state: 'detached' });
    await page.getByRole('tab', { name: 'Đặt cầu' }).click();
    const form = page.locator('.bridge-form');
    await form.getByText('168 m', { exact: false }).first().waitFor({ timeout: 15000 });
    assert.deepEqual(errors, []);
    console.log(`Xưởng 3D (${phone ? '390 px' : 'máy bàn'}): đạt`);
  } catch (e) { await shot('loi').catch(() => {}); console.error(errors); throw e; }
  finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
