// Báo cáo kiểm tra sơ bộ: mở từ nút trên trang, không chạy được script, số vi phạm khớp màn hình, bị chặn thẻ mới thì tải về.
const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const out = process.env.E2E_OUT;

(async () => {
  const browser = await chromium.launch(process.env.E2E_CHROMIUM ? {executablePath:process.env.E2E_CHROMIUM} : {});
  try {
    const context = await browser.newContext({viewport:{width:1180,height:760}, acceptDownloads:true});
    const page = await context.newPage();
    page.setDefaultTimeout(20000);
    await page.route('**/*', r => new URL(r.request().url()).origin === origin ? r.continue() : r.abort());
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button', {name:'Đăng nhập'}).click();
    await page.getByRole('button', {name:'Duyệt bản vẽ'}).click();

    const open = async (sample, check) => {
      await page.getByTestId('sample-' + sample).click();
      const button = page.getByTestId('open-report');
      await button.waitFor({timeout:60000});
      const [report] = await Promise.all([context.waitForEvent('page'), button.click()]);
      await report.getByRole('heading', {name:'Báo cáo kiểm tra sơ bộ'}).waitFor();
      await check(report);
      // Khổ A4 trừ lề còn 180 mm: không ô nào được tràn khi in.
      await report.emulateMedia({media:'print'});
      await report.setViewportSize({width:680, height:900});
      assert.equal(await report.getByText('Nhấn Ctrl+P').isVisible(), false);
      const wide = () => [...document.querySelectorAll('td,th,svg,p,main')].filter(e => e.scrollWidth > e.clientWidth + 1 || e.getBoundingClientRect().right > innerWidth + 1).length;
      assert.equal(await report.evaluate(wide), 0);
      if (out) { fs.mkdirSync(out, {recursive:true}); await report.pdf({path:path.join(out, `bao-cao-${sample}.pdf`), preferCSSPageSize:true}); }
      await report.close();
    };

    await open('highway', async report => {
      assert.equal(await report.getByText('Nhấn Ctrl+P').isVisible(), true);
      const count = Number((await page.getByText(/^Vi phạm \(\d+\)$/).innerText()).match(/\d+/)[0]);
      assert.equal(count, 8);
      await report.getByText(`Có ${count} phát hiện`).waitFor();
      assert.equal(await report.locator('svg').nth(0).locator('.marker').count(), count);
      assert.equal(await report.locator('svg').nth(1).locator('.marker').count(), count);
      // Trang mở từ blob cùng gốc với ứng dụng, nên script chèn vào không được chạy.
      const ran = await report.evaluate(async () => {
        const s = document.createElement('script'); s.textContent = 'window.injected = true'; document.head.append(s);
        await new Promise(r => setTimeout(r, 100));
        return window.injected === true;
      });
      assert.equal(ran, false);
    });

    // Trình chặn cửa sổ: window.open trả null thì báo cáo được tải về kèm lời nhắc.
    await page.evaluate(() => { window.realOpen = window.open; window.open = () => null; });
    const [file] = await Promise.all([page.waitForEvent('download'), page.getByTestId('open-report').click()]);
    assert.equal(file.suggestedFilename(), 'bao-cao-so-bo.html');
    assert.match(fs.readFileSync(await file.path(), 'utf8'), /^<!doctype html>/);
    await page.getByText('Trình duyệt chặn thẻ mới').waitFor();
    await page.evaluate(() => { window.open = window.realOpen; });

    await page.getByRole('button', {name:'Dự án mới'}).click();
    await open('flyover', async report => {
      await report.getByText('QCVN 07-4:2023/BXD').first().waitFor();
      assert.equal(await report.getByText('chưa có luật nào được đánh giá').count(), 0);
      await report.getByText('Chưa kiểm giao cắt cho cầu hiện tại.').waitFor();
      await report.getByRole('heading', {name:'Cầu C1'}).waitFor();
    });
    console.log('PASS báo cáo: hai dự án mẫu, script bị chặn, tải về khi không mở được thẻ mới.');
  } finally { await browser.close(); }
})().catch(e => { console.error(e); process.exit(1); });
