// Người ngoài đăng ký trên điện thoại và dùng ngay: không cài đặt, không tràn màn hình, mở lại vẫn còn đăng nhập, chỉ thấy dữ liệu của mình.
const { chromium, devices } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL;
const out = process.env.E2E_OUT;
const GSI = `window.google = {accounts: {id: {
  initialize(o) { this.o = o; },
  renderButton(el) { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Tiếp tục với Google'; b.onclick = () => this.o.callback({credential: 'token-gia'}); el.append(b); }}}};`;

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? {executablePath:process.env.E2E_CHROMIUM} : {});
  const phone = async () => {
    const context = await browser.newContext({...devices['iPhone 13']});
    context.setDefaultTimeout(20000);
    await context.route('**/*', r => {
      const url = r.request().url();
      if (url === 'https://accounts.google.com/gsi/client') return r.fulfill({contentType:'text/javascript', body:GSI});
      return new URL(url).origin === origin ? r.continue() : r.abort();
    });
    return context;
  };
  const shot = async (page, name) => { if (out) { fs.mkdirSync(out, {recursive:true}); await page.screenshot({path:path.join(out, name + '.png')}); } };
  const join = async (page, name) => {
    await page.goto(origin);
    await page.getByRole('button', {name:'Chưa có tài khoản? Đăng ký'}).click();
    await page.getByLabel('Tên đăng nhập').fill(name);
    await page.getByLabel('Mật khẩu').fill('mat-khau-dai-123');
    await page.getByRole('button', {name:'Tạo tài khoản'}).click();
    await page.getByRole('button', {name:'Đăng xuất'}).waitFor();
  };
  try {
    const an = await phone(), page = await an.newPage();
    await page.goto(origin);
    await page.getByRole('button', {name:'Tiếp tục với Google'}).click();
    await page.getByRole('alert').getByText('Google không xác nhận').waitFor();
    await shot(page, 'dang-nhap');
    await join(page, 'KySu.An');
    await page.getByText('kysu.an · kỹ sư').waitFor();
    await page.getByTestId('ai-line').waitFor();

    const tabs = await page.locator('nav button').allTextContents();
    assert.deepEqual(tabs, ['Hỏi đáp', 'Rà soát hồ sơ', 'Duyệt bản vẽ', 'Giao thông', 'Kho văn bản', 'Hiệu lực', 'Tài khoản']);
    assert.equal(await page.getByRole('heading', {name:/Người dùng/}).count(), 0);
    for (const [i, name] of tabs.entries()) {
      await page.locator('nav button', {hasText:name}).click();
      await page.locator('main .card, main .drawing, main .traffic').first().waitFor();
      await page.waitForTimeout(400);
      const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
      await shot(page, `${i + 1}`);
      assert.ok(wide <= 0, `${name}: tràn ngang ${wide}px`);
    }
    assert.equal(await page.getByText('Nạp văn bản').count(), 0);

    // Hai tab cùng gặp token hết hạn: cả hai vẫn còn đăng nhập, máy chủ không coi là token bị đánh cắp.
    const second = await an.newPage();
    await second.goto(origin);
    await second.getByText('kysu.an · kỹ sư').waitFor();
    for (let i = 0; i < 6; i++) {
      await page.evaluate(() => new Promise(done => {
        localStorage.setItem('access', 'het-han');
        const open = indexedDB.open('dang-nhap', 1);
        open.onsuccess = () => {
          const tx = open.result.transaction('token', 'readwrite'), store = tx.objectStore('token'), get = store.get('pair');
          get.onsuccess = () => store.put({...get.result, access:'het-han'}, 'pair');
          tx.oncomplete = () => { open.result.close(); done(); };
        };
      }));
      await Promise.all([page.reload(), second.reload()]);
      for (const tab of [page, second]) await tab.getByText('kysu.an · kỹ sư').waitFor();
    }
    const mine = async p => p.evaluate(async () => (await fetch('/api/drawing/projects', {headers:{Authorization:'Bearer ' + localStorage.getItem('access')}})).json());
    await page.evaluate(async () => fetch('/api/drawing/projects', {method:'POST', headers:{Authorization:'Bearer ' + localStorage.getItem('access'), 'Content-Type':'application/json'},
      body:JSON.stringify({name:'Cầu của An', crs:'EPSG:5897', design_speed_kmh:80, terrain:'dong_bang'})}));
    assert.equal((await mine(page)).total, 1);

    const other = await (await phone()).newPage();
    await join(other, 'binh');
    assert.equal((await mine(other)).total, 0);

    await page.getByRole('button', {name:'Đăng xuất'}).click();
    await page.getByLabel('Mật khẩu').waitFor();
    await second.reload();
    await second.getByLabel('Mật khẩu').waitFor();

    // Quên mật khẩu: quản trị viên đặt lại, người dùng vào bằng mật khẩu tạm rồi tự đổi.
    const login = async (p, name, password) => {
      await p.getByLabel('Tên đăng nhập').fill(name);
      await p.getByLabel('Mật khẩu').fill(password);
      await p.getByRole('button', {name:'Đăng nhập', exact:true}).click();
      await p.getByRole('button', {name:'Đăng xuất'}).waitFor();
      await p.locator('nav button', {hasText:'Tài khoản'}).click();
    };
    const admin = await (await phone()).newPage();
    admin.on('dialog', d => d.accept());
    await admin.goto(origin);
    await login(admin, 'chu', process.env.E2E_ADMIN_PASSWORD);
    await admin.getByRole('row', {name:/kysu\.an/}).getByRole('button', {name:'Đặt lại mật khẩu'}).click();
    const temporary = await admin.locator('.msg.good code').innerText();
    await shot(admin, 'nguoi-dung');
    assert.ok(await admin.evaluate(() => document.documentElement.scrollWidth - innerWidth) <= 0, 'trang Tài khoản tràn ngang');
    await login(page, 'kysu.an', temporary);
    await page.getByLabel('Mật khẩu hiện tại').fill(temporary);
    await page.getByLabel(/Mật khẩu mới/).fill('mat-khau-rieng-789');
    await page.getByRole('button', {name:'Đổi mật khẩu'}).click();
    await page.getByText('Đã đổi mật khẩu').waitFor();
    await page.getByRole('button', {name:'Đăng xuất'}).click();
    await login(page, 'kysu.an', 'mat-khau-rieng-789');
    console.log('PASS dang-ky');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
