// Gói AI cá nhân: chưa cài, chưa đăng nhập, chọn model, gọi thử, ngừng dùng. Lệnh `claude` là bản giả do run.sh tạo, không gọi mạng.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;
const signedIn = path.join(process.env.E2E_AI, 'da-dang-nhap');

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? {executablePath:process.env.E2E_CHROMIUM} : {});
  try {
    const page = await browser.newPage({viewport:{width:1100,height:800}});
    page.setDefaultTimeout(20000);
    const shot = async name => { if (out) { fs.mkdirSync(out, {recursive:true}); await page.screenshot({path:path.join(out, name + '.png'), fullPage:true}); } };
    await page.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', {name:'Đăng nhập'}).click();
    await page.getByRole('button', {name:'Kết nối AI'}).click();
    const claude = page.getByTestId('ai-claude'), chatgpt = page.getByTestId('ai-chatgpt');

    await claude.getByText('claude auth login').waitFor();
    await chatgpt.getByText('codex login').waitFor();
    assert.equal(await claude.getByRole('button', {name:'Dùng gói này'}).count(), 0);
    await shot('chua-dang-nhap');

    fs.writeFileSync(signedIn, '');
    await page.getByRole('button', {name:'Kiểm tra lại'}).click();
    await claude.getByText('Đã đăng nhập, gói Max.').waitFor();
    await claude.getByLabel('Model').selectOption('opus');
    await claude.getByRole('button', {name:'Dùng gói này'}).click();
    await claude.getByText('đang dùng').waitFor();
    await claude.getByRole('button', {name:'Gọi thử'}).click();
    await page.getByTestId('ai-ok').getByText('Xin chào từ opus').waitFor();
    await shot('dang-dung');

    // Lựa chọn còn nguyên sau khi tải lại trang; đổi model rồi mới được gọi thử tiếp.
    await page.reload();
    await page.getByRole('button', {name:'Kết nối AI'}).click();
    await claude.getByText('đang dùng').waitFor();
    assert.equal(await claude.getByLabel('Model').inputValue(), 'opus');
    await claude.getByLabel('Model').selectOption('sonnet');
    assert.equal(await claude.getByRole('button', {name:'Gọi thử'}).count(), 0);
    await claude.getByRole('button', {name:'Đổi model'}).click();
    await claude.getByRole('button', {name:'Gọi thử'}).click();
    await page.getByTestId('ai-ok').getByText('Xin chào từ sonnet').waitFor();

    // Phiên hết hạn giữa chừng: nói rõ lý do và lệnh cần chạy.
    fs.rmSync(signedIn);
    await claude.getByRole('button', {name:'Gọi thử'}).click();
    await page.getByTestId('ai-error').getByText('claude auth login').waitFor();
    fs.writeFileSync(signedIn, '');
    await claude.getByRole('button', {name:'Ngừng dùng'}).click();
    await claude.getByRole('button', {name:'Dùng gói này'}).waitFor();
    console.log('PASS ai-plan');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
