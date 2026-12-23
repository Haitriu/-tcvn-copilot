const { chromium } = require(process.env.PLAYWRIGHT || 'playwright');
const assert = require('node:assert/strict');
const path = require('node:path');
const origin = process.env.E2E_BASE_URL || 'http://127.0.0.1:5173';
const tile = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC', 'base64');

(async () => {
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ['--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader', '--ignore-gpu-blocklist'] });
  const page = await browser.newPage({viewport:{width:1180,height:700},serviceWorkers:'block'});
  const unexpected = [], errors = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.route(/^https?:/, route => {
    const host = new URL(route.request().url()).origin;
    if (host === origin) return route.continue();
    if (host === 'https://tile.openstreetmap.org')
      return route.fulfill({contentType:'image/png', body:tile, headers:{'Access-Control-Allow-Origin':'*'}});
    unexpected.push(host);
    return route.abort();
  });
  try {
    await page.goto(origin);
    await page.locator('input').first().fill('admin');
    await page.locator('input[type=password]').fill(process.env.E2E_PASSWORD);
    await page.getByRole('button',{name:'Đăng nhập'}).click();
    await page.getByRole('button',{name:'Duyệt bản vẽ'}).click();
    await page.getByPlaceholder('Tên tuyến đường').fill('Kiểm giao cắt mẫu');
    await page.getByTestId('drawing-new-project').click();
    await page.getByTestId('drawing-upload').setInputFiles(path.resolve(__dirname,'../../../samples/drawing/tuyen_mau.xml'));
    await page.getByTestId('drawing-process').click({timeout:30000});
    await page.getByTestId('drawing-viewer').waitFor({timeout:30000});

    // Cầu S2-05 của Dot: bản mặt [0,20] × [-3,3], cao độ 5–6 m. Đặt đúng tọa độ thiết kế.
    const fixture = path.resolve(__dirname,'../../../samples/drawing/s2-05-ngatu-so/bridge.infra.json');
    const tab = name => page.getByRole('tab',{name}).click();
    await tab('Đặt cầu');
    await page.getByText('Đã có tệp mô hình hạ tầng (JSON)',{exact:true}).click();
    await page.getByLabel('Mô hình hạ tầng JSON').setInputFiles(fixture);
    const panel = page.locator('.clearance-panel');
    await page.getByLabel('Cầu cần hiển thị').selectOption('HN01-DEMO-BRIDGE');

    // Chưa đặt cầu thì phải từ chối, không trả kết quả rỗng.
    await tab('Giao cắt');
    await panel.getByRole('button',{name:'Kiểm giao cắt'}).click();
    await panel.getByText('Hãy đặt cầu lên bản đồ trước khi kiểm giao cắt.').waitFor();

    await tab('Đặt cầu');
    await page.getByLabel('Phương pháp đặt').selectOption('snap');
    await page.getByLabel('Điểm thiết kế 1 (Đông, Bắc)').fill('585060.8431,2323614.1757');
    await page.getByLabel('Phương vị thiết kế (°)').fill('90');
    await page.getByLabel('Tim đường tham chiếu').fill('105.82,21.0\n105.82,21.01');
    await page.getByLabel('Điểm chọn trên bản đồ 1').fill('105.82,21.004');
    await page.getByRole('button',{name:'Xem trước phép đặt'}).click();
    await page.waitForFunction(()=>document.querySelector('.placement-panel button.p')?.disabled===false);
    await page.getByRole('button',{name:'Lưu vị trí và xem cầu'}).click();
    await page.getByText('Đã hiển thị cầu 3D.',{exact:true}).waitFor({timeout:30000});
    await page.waitForTimeout(1500);

    await tab('Giao cắt');
    // Vẽ một ô quanh tâm khung nhìn (camera đang nhìn vào đầu cầu).
    const canvas = page.getByTestId('drawing-viewer').locator('canvas');
    const draw = async (low,high) => {
      await panel.getByLabel('Cao độ đáy vật cản (m)').fill(low);
      await panel.getByLabel('Cao độ đỉnh vật cản (m)').fill(high);
      await panel.getByRole('button',{name:'Vẽ vật cản trên bản đồ'}).click();
      await canvas.scrollIntoViewIfNeeded();
      const size = await canvas.boundingBox();
      for (const [dx,dy] of [[-60,-60],[60,-60],[60,60],[-60,60]])
        await page.mouse.click(size.x+size.width/2+dx,size.y+size.height/2+dy,{delay:20});
      await panel.getByRole('button',{name:'Khép vật cản (4 điểm)'}).click();
    };
    const result = async () => {
      await panel.getByRole('button',{name:'Kiểm giao cắt'}).click();
      await panel.getByTestId('clearance-report').waitFor();
      return panel.locator('tbody tr').evaluateAll(rows=>rows.map(r=>({
        name:r.querySelector('button').textContent, result:r.dataset.result,
        cells:[...r.cells].map(c=>c.textContent)})));
    };
    await draw('4','5.5');
    await draw('2','3');
    await draw('','');
    const rows = await result();
    assert.deepEqual(rows.map(r=>[r.name,r.result]),
      [['Vật cản 1','intersects'],['Vật cản 3','insufficient_data'],['Vật cản 2','no_intersection']]);
    assert.equal(rows[1].cells[3],'Chưa đo được','Thiếu cao độ không được ghi thành 0');
    assert.equal(rows[2].cells[3],'2.00 m');
    await panel.getByText('chưa phải kết luận',{exact:false}).waitFor();

    // Yêu cầu khoảng hở phải có nguồn; không có giá trị mặc định.
    await panel.getByLabel('Khoảng hở yêu cầu (m)').fill('2.5');
    await panel.getByRole('button',{name:'Kiểm giao cắt'}).click();
    await panel.getByText('Ghi nguồn của khoảng hở yêu cầu',{exact:false}).waitFor();
    await panel.getByLabel('Nguồn của yêu cầu').fill('Giá trị thử E2E, không phải tiêu chuẩn');
    const compared = await result();
    assert.deepEqual(compared.map(r=>r.cells[5]),['Thấp hơn yêu cầu đã nhập','Chưa so được','Thấp hơn yêu cầu đã nhập']);
    // Lấy tĩnh không theo quy chuẩn: điền trị số kèm nguồn, ghi rõ chưa có người duyệt.
    await panel.getByTestId('clearance-preset').selectOption('NOI_BO');
    assert.equal(await panel.getByLabel('Khoảng hở yêu cầu (m)').inputValue(),'4.5');
    assert.match(await panel.getByLabel('Nguồn của yêu cầu').inputValue(),/QCVN 07-4:2023.*chưa có kỹ sư duyệt/);
    assert.deepEqual((await result()).map(r=>r.cells[5]),['Thấp hơn yêu cầu đã nhập','Chưa so được','Thấp hơn yêu cầu đã nhập']);
    await panel.getByRole('button',{name:'Vật cản 1',exact:true}).click();
    if (process.env.E2E_OUT) {
      require('node:fs').mkdirSync(process.env.E2E_OUT,{recursive:true});
      await page.waitForTimeout(2500);
      await page.screenshot({path:path.join(process.env.E2E_OUT,'clearance.png'),fullPage:false});
    }

    // Đặt lại cầu ở chỗ khác: kết quả cũ phải biến mất và kiểm lại thì hết giao.
    await tab('Đặt cầu');
    await page.getByLabel('Điểm chọn trên bản đồ 1').fill('105.82,21.008');
    await page.waitForFunction(()=>document.querySelector('.placement-panel button.p')?.disabled===false);
    await page.getByRole('button',{name:'Lưu vị trí và xem cầu'}).click();
    await panel.getByTestId('clearance-report').waitFor({state:'detached'});
    await page.getByText('Đã lưu vị trí cầu.',{exact:true}).waitFor();
    await tab('Giao cắt');
    assert.deepEqual(await result(),[]);
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(errors,[]);
    console.log('PASS S2-06: vẽ vật cản, kiểm giao cắt, thiếu cao độ không coi là sạch, đặt lại cầu xóa kết quả cũ.');
  } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1;});
