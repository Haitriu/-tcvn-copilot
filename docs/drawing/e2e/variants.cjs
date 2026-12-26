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
    const avoid = page.getByLabel('Ưu tiên ít chạm nhà');
    assert.equal(await avoid.isChecked(), true);
    await avoid.uncheck(); // phần đầu kiểm riêng nút đếm nhà
    await page.getByLabel('Dời tối đa (m)').fill('900');
    await page.getByTestId('variants-search').click();
    await page.getByRole('alert').getByText('từ trên 0 đến 500 m').waitFor();
    await page.getByLabel('Dời tối đa (m)').fill('150');
    await page.getByTestId('variants-search').click();
    const result = page.getByTestId('variants-result');
    await result.getByText(/^đỉnh tuyến tại Km0\+800 về phía/).waitFor();
    const shifted = Number((await page.getByTestId('variant-count').innerText()).match(/→ (\d+) vi phạm/)[1]);
    // Đếm nhà: chỉ hỏi bản đồ khi bấm; máy chủ bản đồ bận thì báo, không đếm danh sách thiếu.
    const houses = page.getByTestId('route-houses');
    const countHouses = houses.getByRole('button', {name:'Đếm nhà trên tuyến'});
    let asked = 0, busyMap = true;
    await page.route('https://overpass-api.de/**', r => {
      asked++;
      if (busyMap) return r.fulfill({json:{elements:[], remark:'runtime error: Query timed out'}});
      const query = new URLSearchParams(r.request().postData()).get('data');
      const lines = [...query.matchAll(/way\["building"\]\(around:\d+,([^)]*)\)/g)].map(m => m[1].split(',').map(Number));
      assert.ok(lines.length >= 2, 'Phải hỏi cả tuyến cũ và tuyến mới');
      const pairs = line => line.flatMap((v, i) => i % 2 ? [] : [[v, line[i + 1]]]);
      const away = ([lat, lon], line) => Math.min(...pairs(line).slice(1).map(([y, x], i) => {
        const [v, u] = pairs(line)[i], dy = y - v, dx = x - u;
        const t = Math.max(0, Math.min(1, ((lat - v) * dy + (lon - u) * dx) / (dy * dy + dx * dx)));
        return Math.hypot(lat - v - t * dy, lon - u - t * dx);
      }));
      // Nhà vuông 2 m tại đỉnh của tuyến này nằm xa tuyến kia nhất.
      const square = (line, other, d = .00001) => {
        const [lat, lon] = pairs(line).reduce((p, q) => away(q, other) > away(p, other) ? q : p);
        return [[-d,-d],[-d,d],[d,d],[d,-d],[-d,-d]].map(([a, b]) => ({lat:lat + a, lon:lon + b}));
      };
      return r.fulfill({json:{elements:[
        {type:'way', id:1, tags:{building:'yes', name:'Nhà cũ'}, geometry:square(lines[0], lines[1])},
        {type:'relation', id:2, tags:{building:'yes', name:'Nhà mới'}, members:[{type:'way', ref:3, role:'outer', geometry:square(lines[1], lines[0])}]},
        {type:'way', id:3, tags:{building:'yes'}, geometry:square(lines[1], lines[0])},
        {type:'way', id:4, tags:{building:'yes'}, geometry:square(lines[1], lines[0]).slice(0, 3)},
      ]}});
    });
    assert.equal(asked, 0);
    await countHouses.click();
    await houses.getByRole('alert').getByText('Chưa lấy được nhà từ OpenStreetMap').waitFor();
    busyMap = false;
    await countHouses.click();
    await houses.getByText('Phương án 1', {exact:true}).waitFor();
    assert.match(await houses.innerText(), /Bản đang xem\s+1\s+0[\s\S]*Phương án 1\s+1\s+1/); // nhà cũ nay chỉ còn ở sát mép
    await houses.getByText('Chỗ phương án 1 chạm nhà').click();
    await houses.getByRole('listitem').getByText('Nhà mới').waitFor();
    assert.equal(await houses.getByRole('listitem').count(), 1);
    await houses.getByText('Bỏ qua 1 đường bao').waitFor();
    for (const width of [390, 1180]) {
      await page.setViewportSize({width, height:760});
      assert.ok(await houses.locator('.clearance-table').evaluate(e => e.scrollWidth <= e.clientWidth + 1), 'Bảng đếm nhà bị khuất cột');
      if (out) { fs.mkdirSync(out, {recursive:true}); await houses.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, `nha-${width}.png`)}); }
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'Trang bị tràn ngang');
      if (out) { fs.mkdirSync(out, {recursive:true}); await shift.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, `doi-dinh-${width}.png`)}); }
    }
    // Ưu tiên ít chạm nhà: hỏi bản đồ trước khi tìm, bận thì báo và không tìm.
    await page.unroute('https://overpass-api.de/**');
    let wide = '';
    busyMap = true; asked = 0;
    await page.route('https://overpass-api.de/**', r => {
      asked++;
      wide = new URLSearchParams(r.request().postData()).get('data');
      if (busyMap) return r.fulfill({status:504, body:'busy'});
      const line = wide.match(/way\["building"\]\(around:\d+,([^)]*)\)/)[1].split(',').map(Number), d = .00003;
      return r.fulfill({json:{elements:[{type:'way', id:9, tags:{building:'yes'},
        geometry:[[-d,-d],[-d,d],[d,d],[d,-d],[-d,-d]].map(([a, b]) => ({lat:line[2] + a, lon:line[3] + b}))}]}});
    });
    await avoid.check();
    await page.getByTestId('variants-search').click();
    await page.getByRole('alert').getByText('Chưa lấy được nhà từ OpenStreetMap').waitFor();
    assert.equal(await result.count(), 0);
    busyMap = false;
    await page.getByTestId('variants-search').click();
    await houses.getByText('Bản đang xem', {exact:true}).waitFor({timeout:60000});
    assert.ok(Number(wide.match(/around:(\d+)/)[1]) > 200, 'Vùng hỏi phải gồm cả khoảng dời');
    assert.equal(asked, 2, 'Đã có danh sách nhà thì không hỏi bản đồ lần nữa');
    // Chi phí: chỉ tính khoản đã nhập, không có đơn giá gợi ý sẵn.
    const cost = page.getByTestId('cost-compare');
    await cost.getByText('So chi phí sơ bộ').click();
    assert.deepEqual(await cost.locator('input').evaluateAll(l => l.map(i => i.value)), ['', '', '', '', '']);
    assert.equal(await cost.locator('table').count(), 0);
    await cost.getByLabel('Bồi thường một nhà bị chạm').fill('2500000000');
    await cost.getByLabel('Nguồn đơn giá').fill('Số thử');
    assert.equal(await cost.getByLabel('Bồi thường một nhà bị chạm').inputValue(), '2.500.000.000');
    const touched = async () => (await houses.locator('tbody tr').allInnerTexts()).map(t => Number(t.split('\t')[1]));
    const [nowTouched, thenTouched] = await touched();
    const costRow = async i => (await cost.locator('tbody tr').nth(i).innerText()).replace(/\u00a0/g, ' ');
    const billions = n => n ? `${String(n * 2.5).replace('.', ',')} tỷ đồng` : '0 triệu đồng';
    assert.ok((await costRow(0)).includes(billions(nowTouched)), await costRow(0));
    assert.ok((await costRow(1)).includes(billions(thenTouched)), await costRow(1));
    await cost.getByLabel('Đào đất').fill('abc');
    await cost.getByRole('alert').getByText('phải là số không âm').waitFor();
    assert.equal(await cost.locator('table').count(), 0);
    await cost.getByLabel('Đào đất').fill('0');
    await cost.getByLabel('Mặt đường').fill('1.000.000');
    await cost.getByText('Gồm: đào đất, mặt đường, bồi thường một nhà bị chạm. Nguồn đơn giá: Số thử.').waitFor();
    await page.setViewportSize({width:390, height:760});
    assert.ok(await cost.locator('.clearance-table').evaluate(e => e.scrollWidth <= e.clientWidth + 1), 'Bảng chi phí bị khuất cột');
    if (out) { await cost.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'chi-phi-390.png')}); }
    if (out) { await shift.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'tranh-nha-390.png')}); }
    await page.setViewportSize({width:1180, height:760});
    await shift.uncheck();
    await page.getByTestId('variants-search').click();
    await result.getByText(/^đỉnh tuyến tại/).waitFor({state:'detached'});
    // Không lấy nhà thì khoản nhà bị bỏ ở mọi phương án và nói rõ.
    await cost.getByText('So chi phí sơ bộ').click();
    await cost.getByText('Chưa tính bồi thường một nhà bị chạm vì thiếu khối lượng.').waitFor();
    // Ưu tiên rẻ hơn: phải có đơn giá đào và đắp do người dùng nhập; phương án 1 vẫn giảm vi phạm và rẻ hơn bản đang xem.
    const panel = page.locator('.variants-panel');
    const cheap = page.getByLabel('Ưu tiên rẻ hơn');
    assert.equal(await cheap.isChecked(), false);
    await cheap.check();
    await page.getByTestId('variants-search').click();
    await page.getByRole('alert').getByText('hãy nhập đơn giá cả đào đất và đắp đất').waitFor();
    const field = name => panel.locator('.cost-fields').first().getByLabel(name);
    await field('Đào đất').fill('80000');
    await field('Đắp đất').fill('120000');
    await page.getByLabel('Đổi cao độ tối đa (m)').fill('20');
    await page.getByTestId('variants-search').click();
    await page.getByRole('alert').getByText('từ trên 0 đến 15 m').waitFor();
    await page.getByLabel('Đổi cao độ tối đa (m)').fill('5');
    const [reply] = await Promise.all([page.waitForResponse(r => r.url().endsWith('/variants') && r.request().method() === 'POST', {timeout:90000}),
      page.getByTestId('variants-search').click()]);
    assert.deepEqual(reply.request().postDataJSON().prices, {cut:80000, fill:120000, surface:1000000});
    const priced = await reply.json();
    const total = (e, area) => e.cut_m3 * 80000 + e.fill_m3 * 120000 + area * 1e6;
    assert.ok(total(priced.variant_earthworks[0], priced.variant_surfaces[0]) < total(priced.earthwork, priced.surface_m2));
    await cost.getByText(/^Gồm: đào đất, đắp đất, mặt đường/).waitFor();
    assert.equal(await cost.locator('tbody tr').count(), priced.variants.length + 1);
    // Đổi đơn giá sau khi tìm thì nhắc tìm lại, vì thứ hạng theo giá cũ.
    await field('Đắp đất').fill('130000');
    await result.getByText('Bạn đã đổi lựa chọn hoặc đơn giá sau khi tìm.').waitFor();
    await field('Đắp đất').fill('120000');
    await result.getByText('Bạn đã đổi lựa chọn hoặc đơn giá sau khi tìm.').waitFor({state:'detached'});
    await page.setViewportSize({width:390, height:760});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), 'Trang tràn ngang trên điện thoại');
    if (out) { await cheap.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 're-hon-390.png')}); }
    await page.setViewportSize({width:1180, height:760});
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
    // Có cầu trên tuyến: ưu tiên rẻ hơn thì cầu đứng yên; không ưu tiên thì báo rõ phương án làm cầu xê dịch.
    const declared = await page.request.post(reply.url().replace(/variants$/, 'infra/bridge'), {
      headers:{authorization:reply.request().headers().authorization},
      data:{id:'C1', sta_from:1500, spans:[{length:40, girder_type:'I', deck_depth:2}, {length:40, girder_type:'I', deck_depth:2}]}});
    assert.equal(declared.status(), 200, await declared.text());
    await page.getByRole('tab', {name:'Phương án'}).click();
    const find = async () => (await Promise.all([page.waitForResponse(r => r.url().endsWith('/variants') && r.request().method() === 'POST', {timeout:90000}),
      page.getByTestId('variants-search').click()]))[0].json();
    const heldBridge = await find();
    assert.ok(heldBridge.notes.some(n => n.startsWith('Giữ nguyên vị trí và cao độ của cầu C1')), heldBridge.message);
    assert.ok(heldBridge.variant_bridge_warnings.every(w => !w.some(t => t.includes('lệch tới'))));
    await cheap.uncheck();
    const loose = await find();
    assert.ok(loose.variant_bridge_warnings[0].some(t => t.includes('cầu C1 lệch tới')), JSON.stringify(loose.variant_bridge_warnings));
    await result.getByText(/làm tim cầu C1 lệch tới/).waitFor();
    await page.setViewportSize({width:390, height:760});
    // Bảng trước và sau phải thấy đủ cột trên điện thoại, không phải vuốt ngang mới biết còn cột "Sau".
    for (const table of await result.locator('.clearance-table:visible').all())
      assert.ok(await table.evaluate(e => e.scrollWidth <= e.clientWidth + 1), `Bảng bị khuất cột: ${await table.innerText()}`);
    if (out) { await result.getByText(/làm tim cầu C1 lệch tới/).scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'cau-390.png')}); await result.screenshot({path:path.join(out, 'ket-qua-390.png')}); }
    await page.setViewportSize({width:1180, height:760});
    // Pháp lý: tra hiệu lực các tiêu chuẩn bộ luật đang dựa vào, không bao giờ báo "đạt".
    await page.getByRole('tab', {name:'Pháp lý'}).click();
    const legal = page.getByTestId('legal-panel');
    await legal.getByRole('row', {name:/QCVN 117:2024\/BGTVT/}).getByText('Chưa tra được').waitFor();
    await legal.getByText('Phần pháp lý chưa kiểm').waitFor();
    // Danh mục hồ sơ: lọc theo khai báo, đánh dấu còn nguyên sau khi tải lại trang dữ liệu.
    const dossier = page.getByTestId('dossier');
    await dossier.getByLabel(/Báo cáo phải lập/).selectOption('ktkt');
    await dossier.locator('[data-item=bcnckt]').waitFor({state:'detached'});
    // Môi trường và phòng cháy: từ "cần xác định" thành "cần có" hoặc bỏ khỏi danh mục theo khai báo.
    await dossier.locator('[data-item=danh-gia-moi-truong][data-need=check]').waitFor();
    await dossier.getByLabel(/trường hợp nào về môi trường/).selectOption('dat50');
    await dossier.locator('[data-item=danh-gia-moi-truong][data-need=required]').waitFor();
    await dossier.locator('[data-item=giay-phep-moi-truong][data-need=check]').waitFor();
    await dossier.getByLabel(/nước thải, khí thải hay chất thải/).selectOption('vua');
    await dossier.locator('[data-item=dang-ky-moi-truong][data-need=required]').waitFor();
    await dossier.locator('[data-item=giay-phep-moi-truong]').waitFor({state:'detached'});
    await page.setViewportSize({width:390, height:844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth) <= 390, 'Câu hỏi môi trường không tràn ngang');
    if (out) { await dossier.locator('[data-item=dang-ky-moi-truong]').scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'moi-truong-390.png')}); await dossier.getByLabel(/nước thải, khí thải hay chất thải/).scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'moi-truong-hoi-390.png')}); }
    await page.setViewportSize({width:1180, height:760});
    await dossier.getByLabel(/thẩm định thiết kế phòng cháy/).selectOption('khong');
    await dossier.locator('[data-item=nghiem-thu-phong-chay]').waitFor({state:'detached'});
    // Nguồn vốn quyết định nhánh đấu thầu hay PPP.
    const invest = dossier.getByLabel(/^Hình thức đầu tư/);
    const funding = await invest.inputValue();
    await invest.selectOption('ppp');
    await dossier.locator('[data-item=hop-dong-ppp][data-need=required]').waitFor();
    await dossier.locator('[data-item=ke-hoach-nha-thau]').waitFor({state:'detached'});
    await invest.selectOption('cong');
    await dossier.locator('[data-item=ke-hoach-nha-thau]').waitFor();
    await dossier.locator('[data-item=chu-truong-cong][data-need=check]').waitFor();
    await dossier.locator('[data-item=hop-dong-ppp]').waitFor({state:'detached'});
    await invest.selectOption(funding);
    // Thu hồi đất: chỉ hỏi tái định cư khi có hộ phải chuyển chỗ ở.
    await dossier.getByLabel(/^Có phải thu hồi đất/).selectOption('co');
    await dossier.locator('[data-item=quyet-dinh-thu-hoi-dat][data-need=required]').waitFor();
    await dossier.locator('[data-item=bo-tri-tai-dinh-cu]').waitFor({state:'detached'});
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
    // Bản mẫu dốc ngang 2 %: chưa đủ cho mặt đá dăm (từ 2,5 %), nên loại mặt đường đã chọn phải tới được phần kiểm.
    await page.getByText('Chưa chọn loại mặt đường').waitFor();
    await page.getByTestId('surface').selectOption('da_dam');
    // Cấp đường chỉ hiện loại có ghi tốc độ đang chọn; đổi sang tốc độ không hợp thì phải chọn lại.
    const street = page.getByTestId('street'), speed = page.getByLabel('Tốc độ thiết kế');
    await street.selectOption('truc_chinh');
    await speed.selectOption('40');
    assert.equal(await street.inputValue(), '');
    assert.deepEqual(await street.locator('option').allInnerTexts(), ['Chưa rõ', 'Đường khu vực', 'Đường phân khu vực']);
    await speed.selectOption('60');
    await street.selectOption('truc_chinh');
    await page.setViewportSize({width:390, height:844});
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth) <= 390, 'Biểu mẫu không tràn ngang');
    for (const field of [street, page.getByTestId('surface')]) assert.ok((await field.boundingBox()).height >= 44, 'Ô chọn đủ lớn để chạm');
    if (out) { await street.scrollIntoViewIfNeeded(); await page.screenshot({path:path.join(out, 'cap-duong-390.png')}); }
    await page.setViewportSize({width:1280, height:800});
    const creating = page.waitForRequest(q => q.method() === 'POST' && q.url().endsWith('/drawing/projects'));
    await page.getByText('Chưa chọn loại mặt đường').waitFor({state:'detached'});
    await page.getByTestId('drawing-new-project').click();
    assert.equal((await creating).postDataJSON().street, 'truc_chinh');
    await page.getByTestId('drawing-upload').setInputFiles(path.join(root, 'samples/drawing/tuyen_mau.xml'));
    await page.getByText('Đã tải lên').waitFor();
    await page.getByTestId('drawing-process').click();
    await page.getByTestId('violation-row').first().waitFor({timeout:60000});
    const urban = await page.getByTestId('violation-row').allInnerTexts();
    assert.ok(urban.some(t => t.includes('V-GMAX-DT')) && !urban.some(t => /\bH-RMIN\b(?!-DT)/.test(t)), urban.join('\n'));
    assert.ok(urban.some(t => t.includes('X-FALL-DT')), urban.join('\n'));
    // Bản mẫu có đoạn chỉ 2 làn cả hai chiều, đường trục chính cần 4; dải phân cách 5 m thì đủ rộng.
    assert.ok(urban.some(t => t.includes('X-COUNT-DT')), urban.join('\n'));
    const median = page.getByRole('row').filter({has:page.getByRole('rowheader', {name:'X-MEDIAN-DT', exact:true})});
    assert.match(await median.textContent(), /Không thấy vi phạm/);
    assert.equal(await page.locator('.drawing-panel .msg.good').count(), 0);
    if (out) await page.screenshot({path:path.join(out, 'do-thi.png')});
    console.log(`PASS G5: ${from} → ${to} vi phạm, áp dụng, chạy lại khớp, quay lại bản cũ.`);
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
