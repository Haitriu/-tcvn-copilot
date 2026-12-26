// Trang Giao thông: nạp ví dụ giả, chạy, đối chiếu số trên màn hình với phản hồi API, quá tải, phương án xấu hơn, ô trống, tệp JSON, vai viewer.
// Chạy: E2E_PASSWORD=... PLAYWRIGHT=<đường dẫn module playwright> [E2E_BASE_URL=http://127.0.0.1:5173] node docs/drawing/e2e/traffic.cjs
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const origin = new URL(process.env.E2E_BASE_URL || 'http://127.0.0.1:5173').origin;
const sample = JSON.parse(fs.readFileSync(path.resolve(__dirname, '../../../samples/traffic/g4-03-estimate/request.json'), 'utf8'));
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');
const vi = (v, d) => v.toLocaleString('vi-VN', { minimumFractionDigits: d, maximumFractionDigits: d });

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM });
  const errors = [], unexpected = [];
  async function open(username, password) {
    const context = await browser.newContext({ viewport: { width: 1440, height: 900 }, serviceWorkers: 'block' });
    const page = await context.newPage();
    page.setDefaultTimeout(10000);
    page.on('pageerror', error => errors.push(error.message));
    page.on('dialog', dialog => dialog.accept());
    await page.route(/^https?:/, route => {
      const host = new URL(route.request().url()).origin;
      if (host === origin) return route.continue();
      if (host === 'https://tile.openstreetmap.org') return route.fulfill({ contentType: 'image/png', body: tile, headers: { 'Access-Control-Allow-Origin': '*' } });
      unexpected.push(host);
      return route.abort();
    });
    await page.goto(origin);
    await page.locator('input').first().fill(username);
    await page.locator('input[type=password]').fill(password);
    await page.getByRole('button', { name: 'Đăng nhập' }).click();
    await page.getByRole('button', { name: 'Giao thông', exact: true }).click();
    return page;
  }
  // Phản hồi về trước khi trang vẽ xong. Nút trở lại tên cũ cùng lúc kết quả hoặc dòng báo lỗi hiện ra.
  const settled = (page, name) => page.getByRole('button', { name, exact: true }).waitFor();
  const runEstimate = async page => {
    const [response] = await Promise.all([
      page.waitForResponse(r => r.url().endsWith('/traffic/estimate')),
      page.getByRole('button', { name: 'Chạy ước tính' }).click(),
    ]);
    await settled(page, 'Chạy ước tính');
    return { status: response.status(), sent: response.request().postDataJSON(), data: await response.json() };
  };
  // Số trên ba thẻ và bảng từng hướng phải đúng bằng số trong phản hồi API (đã làm tròn).
  const checkNumbers = async (page, data) => {
    const [a, b] = [data.scenarios.existing, data.scenarios.project];
    const worst = s => Math.max(...s.links.map(l => l.vc), ...s.junctions.flatMap(j => j.movements.map(m => m.vc)));
    for (const [id, digits, of] of [
      ['delay', 1, s => s.totals.average_delay_s], ['time', 1, s => s.totals.total_travel_time_veh_h], ['vc', 2, worst],
    ]) {
      const card = page.getByTestId(`traffic-card-${id}`);
      assert.equal(await card.getByTestId('before').innerText(), vi(of(a), digits), `Thẻ ${id}, trước`);
      assert.equal(await card.getByTestId('after').innerText(), vi(of(b), digits), `Thẻ ${id}, sau`);
    }
    for (const m of a.junctions[0].movements) {
      const after = b.junctions[0].movements.find(x => x.connection === m.connection) ?? b.links.find(l => l.id === m.connection);
      const arm = edge => `Nhánh ${edge.split('_')[1].toUpperCase()}`;
      const text = await page.getByTestId('traffic-move').filter({ hasText: `${arm(m.from_edge)} → ${arm(m.to_edge)}` }).innerText();
      for (const vc of [m.vc, after.vc]) assert.ok(text.includes(vi(vc, 2)), `${m.connection}: bảng thiếu v/c ${vi(vc, 2)}: ${text}`);
      assert.ok(text.includes(vi(m.delay_s, 1)), `${m.connection}: bảng thiếu độ trễ`);
      assert.equal(await page.locator(`[data-move="${m.connection}"][data-vc="${m.vc}"]`).count() > 0, true, 'Sơ đồ dùng đúng v/c của API');
    }
    assert.deepEqual(await page.getByTestId('traffic-cycle').allInnerTexts(), [a, b].map(s => `${vi(s.junctions[0].cycle_s, 1)} giây`));
    assert.equal(await page.getByTestId('traffic-warnings').locator('li').count(), data.warnings.length, 'Hiện đủ cảnh báo');
    const notes = await page.getByTestId('traffic-notes').innerText();
    for (const note of data.method_notes) assert.ok(notes.includes(note), `Thiếu ghi chú: ${note}`);
    assert.match(await page.getByTestId('traffic-label').innerText(), /^Ước tính sơ bộ, chưa hiệu chỉnh với số đếm thực/);
    assert.doesNotMatch(await page.locator('main').innerText(), /(^|[^\p{L}])đạt([^\p{L}]|$)/iu, 'Trang không được kết luận "đạt"');
  };

  try {
    const page = await open('admin', process.env.E2E_PASSWORD);
    const badge = page.getByTestId('traffic-origin');
    const volume = page.getByLabel('Nhánh A → Nhánh B: lưu lượng');

    // Mẫu trống: 4 nhánh, 12 hướng, không ô số nào điền sẵn.
    await page.getByRole('button', { name: 'Nạp ví dụ giả' }).waitFor();
    assert.equal(await page.getByLabel(/→ .*: lưu lượng$/).count(), 12);
    assert.deepEqual([...new Set(await page.locator('.traffic input[type=number]').evaluateAll(list => list.map(i => i.value)))], ['']);
    assert.equal(await badge.count(), 0);
    let result = await runEstimate(page);
    assert.equal(result.status, 422);
    await page.getByTestId('traffic-problems').getByText('Thời gian tổn thất mỗi pha').or(page.getByText(/ô khác, đã viền đỏ/)).first().waitFor();
    assert.equal(await page.getByLabel('Thời gian tổn thất mỗi pha').getAttribute('aria-invalid'), 'true');

    // Ví dụ giả: gửi đúng số của mẫu gốc, nhãn hiện rõ.
    await page.getByRole('button', { name: 'Nạp ví dụ giả' }).click();
    assert.equal(await badge.innerText(), 'Ví dụ giả, chưa hiệu chỉnh');
    result = await runEstimate(page);
    assert.equal(result.status, 200);
    assert.deepEqual(result.sent, sample, 'Ví dụ trên giao diện phải gửi đúng mẫu G4-03');
    await checkNumbers(page, result.data);
    assert.equal(await page.getByTestId('traffic-worse').count(), 0);

    // Tìm hướng làm cầu: số trên màn hình là số của API, chọn một hướng thì bảng nhập và kết quả đổi theo.
    const options = page.getByTestId('traffic-options');
    const findOptions = async () => {
      const [response] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/traffic/options')),
        options.getByRole('button', { name: 'Tìm hướng làm cầu' }).click()]);
      await settled(page, 'Tìm hướng làm cầu');
      return response;
    };
    const width = options.getByLabel('Cầu để thử: năng lực');
    assert.equal(await width.inputValue(), '1800', 'Lấy sẵn số của cầu đang khai ở bảng 5');
    await width.fill('');
    assert.equal((await findOptions()).status(), 422);
    assert.deepEqual(await page.getByTestId('traffic-problems').locator('li').allInnerTexts(), ['Cầu để thử: năng lực: chưa nhập']);
    await page.getByTestId('traffic-problems').getByRole('button').click();
    assert.equal(await width.evaluate(e => e === document.activeElement), true);
    await width.fill('1800');
    const found = await (await findOptions()).json();
    await options.getByRole('button', { name: `Xem cả ${found.options.length} phương án` }).click();
    const shown = await options.getByTestId('option-row').allInnerTexts();
    assert.equal(shown.length, found.options.length);
    found.options.forEach((o, i) => assert.ok(shown[i].includes(`trễ ${vi(o.average_delay_s, 1)} giây/xe`), shown[i]));
    assert.match(await options.getByTestId('best-two_way').innerText(), /^Nhánh A ↔ Nhánh C, hai chiều: độ trễ trung bình/);
    const pick = found.options.find(o => o.kind === 'two_way' && o.id !== found.best.two_way.id);
    const [used] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/traffic/estimate')),
      options.getByRole('button', { name: 'Dùng Nhánh A ↔ Nhánh B, hai chiều' }).click()]);
    await settled(page, 'Chạy ước tính');
    assert.deepEqual(used.request().postDataJSON().project.operations.map(o => o.connection).sort(), [...pick.connections].sort());
    const picked = await used.json();
    assert.ok(Math.abs(picked.scenarios.project.totals.average_delay_s - pick.average_delay_s) < 1e-6);
    await checkNumbers(page, picked);
    assert.equal(await options.getByText('Số liệu đã đổi sau khi tìm.').count(), 0, 'Chọn hướng khác không làm danh sách thành cũ');
    assert.ok(await options.getByRole('button', { name: 'Dùng Nhánh A ↔ Nhánh C, hai chiều' }).isEnabled());
    if (process.env.E2E_OUT) {
      fs.mkdirSync(process.env.E2E_OUT, { recursive: true });
      await options.screenshot({ path: path.join(process.env.E2E_OUT, 'huong-cau.png') });
    }
    await page.setViewportSize({ width: 390, height: 800 });
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Trang tràn ngang trên điện thoại');
    for (const b of await options.getByRole('button').all()) assert.ok((await b.boundingBox()).height >= 44, 'Nút nhỏ hơn 44 px');
    if (process.env.E2E_OUT) await options.screenshot({ path: path.join(process.env.E2E_OUT, 'huong-cau-390.png') });
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole('button', { name: 'Nạp ví dụ giả' }).click();
    await runEstimate(page);

    // Tăng một lưu lượng cho quá tải: nhãn đổi, kết quả cũ bị đánh dấu, có cảnh báo v/c ≥ 1.
    await volume.fill('3000');
    assert.equal(await badge.innerText(), 'Sửa từ ví dụ giả, chưa hiệu chỉnh');
    await page.getByTestId('traffic-stale').waitFor();
    result = await runEstimate(page);
    assert.ok(result.data.scenarios.project.junctions[0].max_vc >= 1);
    await checkNumbers(page, result.data);
    assert.match(await page.getByTestId('traffic-warnings').innerText(), /Nhánh A → Nhánh B: v\/c = \d+\.\d+ ≥ 1/);
    await page.getByTestId('traffic-overload').getByText('Nhánh A → Nhánh B').waitFor();

    // Công thức hiển thị phải là công thức đang dùng; để trống T thì giả định được nói rõ, không báo lỗi.
    const notes = page.getByTestId('traffic-notes');
    assert.match(await notes.innerText(), /HCM 2000/);
    assert.doesNotMatch(await notes.innerText(), /tất định|độ trễ Webster/);
    await page.getByText('Trễ tại nút theo HCM 2000 với thời đoạn T = 1 giờ', { exact: false }).waitFor();
    const period = page.getByLabel('Thời đoạn phân tích');
    await period.fill('');
    result = await runEstimate(page);
    assert.equal(result.status, 200);
    assert.equal(result.sent.demand.analysis_period_h, undefined);
    assert.match(await notes.innerText(), /giả định T = 1 giờ/);
    await period.fill('1');

    // Cầu quá dài và hẹp: phải nói rõ là xấu hơn.
    await volume.fill('900');
    await page.getByLabel('Cầu vượt Nhánh A → Nhánh C: năng lực').fill('100');
    result = await runEstimate(page);
    assert.ok(result.data.comparison.totals.average_delay_s.change > 0);
    await checkNumbers(page, result.data);
    await page.getByTestId('traffic-worse').getByText('Phương án xấu hơn hiện trạng').waitFor();
    assert.match(await page.getByTestId('traffic-card-delay').innerText(), /xấu hơn/);

    // Tải xuống rồi tải lên lại: cùng số liệu, vẫn nhớ là sửa từ ví dụ giả.
    const [saved] = await Promise.all([page.waitForEvent('download'), page.getByRole('button', { name: 'Tải xuống JSON' }).click()]);
    const file = fs.readFileSync(await saved.path());
    await page.getByRole('button', { name: 'Xóa để nhập mới' }).click();
    assert.equal(await badge.count(), 0);
    const picker = page.getByLabel('Tệp số liệu giao thông JSON');
    await picker.setInputFiles({ name: 'giao-thong.json', mimeType: 'application/json', buffer: file });
    await badge.waitFor();
    assert.equal(await badge.innerText(), 'Sửa từ ví dụ giả, chưa hiệu chỉnh');
    result = await runEstimate(page);
    assert.deepEqual(result.sent, JSON.parse(file));
    // Tệp có phần bảng không sửa được thì từ chối, không âm thầm bỏ bớt.
    const extra = structuredClone(sample);
    extra.project.operations.push({ op: 'set_edge_capacity', edge: 'arm_a_in', capacity_veh_h: 4000 });
    await picker.setInputFiles({ name: 'khac.json', mimeType: 'application/json', buffer: Buffer.from(JSON.stringify(extra)) });
    await page.getByText('Tệp có phần mà bảng này chưa sửa được (tại project.operations', { exact: false }).waitFor();

    // Bỏ trống một ô: chỉ đúng ô đó bị báo, bấm vào tên thì con trỏ tới ô.
    await volume.fill('');
    result = await runEstimate(page);
    assert.equal(result.status, 422);
    const items = page.getByTestId('traffic-problems').locator('li');
    assert.deepEqual(await items.allInnerTexts(), ['Nhánh A → Nhánh B: lưu lượng: chưa nhập']);
    assert.equal(await page.locator('[aria-invalid=true]').count(), 1);
    assert.equal(await volume.getAttribute('aria-invalid'), 'true');
    assert.equal(await page.getByTestId('traffic-results').count(), 0, 'Không để kết quả cũ cạnh lỗi');
    await items.getByRole('button').click();
    assert.equal(await volume.evaluate(e => e === document.activeElement), true);
    // Dòng bão hòa thiếu do mô hình báo (không phải pydantic) cũng phải chỉ đúng ô.
    await volume.fill('900');
    await page.getByLabel('Nhánh B → Nhánh A: dòng bão hòa').fill('');
    await runEstimate(page);
    assert.deepEqual(await items.allInnerTexts(), ['Nhánh B → Nhánh A: dòng bão hòa: chưa nhập']);

    // Dựng 3D hướng đã chọn: mở bản nháp với tên hướng, không tự điền tĩnh không, trả chiều dài thật về trang này.
    await page.getByRole('button', { name: 'Nạp ví dụ giả' }).click();
    assert.equal((await findOptions()).status(), 200);
    // Cầu một chiều: bản nháp hiểu đúng, không hỏi dải phân cách.
    await options.getByRole('button', { name: /^Dựng 3D .*một chiều/ }).first().click();
    await page.getByTestId('from-traffic').getByText(/^Cầu vượt Nhánh . → Nhánh ., một chiều$/).waitFor();
    assert.match(await page.getByTestId('from-traffic').innerText(), /1800 xe\/giờ\. [\s\S]*đầu xe đi vào trước/);
    assert.ok(await page.getByLabel('Cầu một chiều').isChecked());
    await page.getByTestId('brief').getByLabel('Tổng số làn').waitFor();
    assert.equal(await page.getByTestId('brief').getByLabel('Dải phân cách (m)').count(), 0);
    await page.getByRole('button', { name: 'Giao thông', exact: true }).click();
    assert.equal((await findOptions()).status(), 200);
    await page.setViewportSize({ width: 390, height: 800 });
    const build3d = options.getByRole('button', { name: 'Dựng 3D Nhánh A ↔ Nhánh C, hai chiều' });
    if (process.env.E2E_OUT) await options.screenshot({ path: path.join(process.env.E2E_OUT, 'dung-3d-390.png') });
    await build3d.click();
    const from = page.getByTestId('from-traffic'), brief = page.getByTestId('brief');
    await from.getByText('Cầu vượt Nhánh A ↔ Nhánh C', { exact: true }).waitFor();
    assert.match(await from.innerText(), /cầu dài 300 m, tốc độ 39,6 km\/h, 1800 xe\/giờ mỗi chiều/);
    assert.equal(await brief.getByLabel('Tĩnh không dưới cầu (m)').inputValue(), '');
    assert.equal(await brief.locator('small[data-from="Trong câu"]').count(), 0, 'Không số nào được coi là người dùng đã nói');
    await page.getByTestId('brief-clearance').getByRole('button', { name: /đường cấp đô thị/ }).click();
    const send = from.getByRole('button', { name: /^Dùng \d+ m để tính lại giao thông$/ });
    const metres = (await send.innerText()).match(/\d+/)[0];
    await page.getByTestId('brief-length').getByText(`Tuyến cần dài ít nhất ${metres} m`).waitFor();
    assert.ok(+metres > 315 && (await send.boundingBox()).height >= 42);
    await send.click();
    await from.getByText(`Đã ghi ${metres} m vào trang Giao thông.`, { exact: false }).waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Trang tràn ngang trên điện thoại');
    if (process.env.E2E_OUT) await brief.screenshot({ path: path.join(process.env.E2E_OUT, 'ban-nhap-390.png') });
    // Dự án mang tên hướng đã chọn. Phần dựng 3D sau đó đã có bài brief.cjs.
    const canvas = page.locator('.site-map canvas');
    for (const dx of [-120, 120]) {
      await canvas.scrollIntoViewIfNeeded();
      const box = await canvas.boundingBox();
      await page.mouse.click(box.x + box.width / 2 + dx, box.y + box.height / 2);
      await page.waitForTimeout(400);
    }
    await page.getByLabel('Tôi đã xem lại số liệu và vị trí.').check();
    await page.route('**/api/drawing/projects', route => route.abort());
    const [made] = await Promise.all([page.waitForRequest(q => q.url().endsWith('/drawing/projects') && q.method() === 'POST'), page.getByTestId('brief-build').click()]);
    assert.equal(made.postDataJSON().name, 'Cầu vượt Nhánh A ↔ Nhánh C');
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.getByRole('button', { name: 'Giao thông', exact: true }).click();
    assert.equal(await options.getByLabel('Cầu để thử: chiều dài').inputValue(), metres);
    assert.equal(await page.getByLabel('Cầu vượt Nhánh A → Nhánh C: chiều dài').inputValue(), metres);
    await options.getByText('Số liệu đã đổi sau khi tìm.', { exact: false }).waitFor();
    // Bỏ bản nháp thì lần mở sau không còn nhắc chuyện giao thông.
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await from.waitFor();
    await page.getByRole('button', { name: 'Bỏ bản nháp này' }).click();
    await page.getByRole('button', { name: 'Giao thông', exact: true }).click();
    await page.getByRole('button', { name: 'Duyệt bản vẽ' }).click();
    await page.getByTestId('sample-flyover').waitFor();
    assert.equal(await from.count(), 0);

    // Vai viewer dùng được trọn vẹn.
    const viewer = { username: `xem_${Date.now()}`, password: crypto.randomBytes(18).toString('base64url') };
    const status = await page.evaluate(async body => (await fetch('/api/admin/users', {
      method: 'POST', headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${localStorage.getItem('access')}` }, body: JSON.stringify(body),
    })).status, { ...viewer, role: 'viewer' });
    assert.equal(status, 201);
    const other = await open(viewer.username, viewer.password);
    await other.getByRole('button', { name: 'Nạp ví dụ giả' }).click();
    result = await runEstimate(other);
    assert.equal(result.status, 200);
    await checkNumbers(other, result.data);
    await other.getByRole('button', { name: 'Tìm hướng làm cầu' }).click();
    await other.getByRole('button', { name: 'Dùng Nhánh A ↔ Nhánh C, hai chiều' }).waitFor();
    assert.equal(await other.getByRole('button', { name: /^Dựng 3D/ }).count(), 0, 'Viewer không tạo được dự án');

    assert.deepEqual(errors, []);
    assert.deepEqual(unexpected, []);
    console.log('PASS giao thông: số khớp API, quá tải, xấu hơn, ô trống, tệp JSON, viewer');
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exit(1); });
