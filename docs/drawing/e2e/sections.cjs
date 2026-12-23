// SECTIONS=1 E2E_GROUP=workspace bash e2e/run.sh. Thêm NO_GL=1 để kiểm CAD độc lập.
const assert = require("node:assert/strict");

module.exports = async function sections({page,viewer,shot,webgl}) {
  const click = name => viewer.getByRole("button",{name,exact:true}).click({timeout:60000});
  const field = viewer.getByLabel("Nhập lý trình (m)");
  const go = async value => {await field.fill(value);await field.press("Enter");};
  const direction = viewer.getByLabel("Hướng giữ lại");
  const station = async () => Number(await viewer.locator(".vis-inspector").getAttribute("data-station"));
  if(webgl) await click("2D CAD");
  await field.waitFor({timeout:6000});
  await click("Toàn màn hình");
  const posts=viewer.getByLabel("Cọc trên tuyến");
  const first=await posts.locator("option").nth(1).getAttribute("value");
  await posts.selectOption(first);
  assert.equal(await station(),Number(first));
  await go("222,75");
  assert.equal(await station(),222.75);
  await go("9999999");
  assert.equal(await station(),222.75);
  await viewer.getByText(/Ngoài phạm vi/).waitFor();
  await go("210");
  await direction.selectOption("back");
  await click("Đặt A–A");
  await go("292.5");
  await direction.selectOption("right");
  await click("Đặt B–B");
  await click("Lưu A/B");
  await viewer.getByText(/Đã lưu A–A/).waitFor({timeout:10000});
  await click("Đặt A–A");
  if (!webgl) {
    await page.keyboard.press("Escape");
    await page.getByRole("button",{name:"Dự án mới",exact:true}).click();
    await page.getByRole("button",{name:"Mở kết quả",exact:true}).first().click();
    await viewer.locator("svg .span").first().waitFor({timeout:60000});
    await click("Toàn màn hình");
  }
  await click("Mở A/B");
  await viewer.getByText(/Đã mở A–A/).waitFor({timeout:10000});
  await click("A–A");
  assert.equal(await station(),210);
  assert.equal(await direction.inputValue(),"back");
  await click("Bình đồ");
  await viewer.locator("svg .cut").nth(1).locator("circle").click();
  assert.equal(await station(),292.5);
  assert.equal(await direction.inputValue(),"right");
  await shot("plan-ab");
  await click("Trắc dọc");
  await click("A–A");
  await shot("profile-ab");
  await click("Mặt cắt");
  assert.match(await viewer.locator("svg[data-sheet]").textContent(),/A–A/);
  // Mặt cắt lấy từ máy chủ và đổi theo lý trình: giữa nhịp chỉ có bản mặt cầu, tại trụ có thêm trụ.
  const exact = viewer.getByTestId("exact-section");
  await exact.locator('[data-kind=deck]').waitFor();
  assert.equal(await exact.locator('[data-kind=pier]').count(),0);
  await go("275");
  await exact.locator('[data-kind=pier]').first().waitFor();
  const [saved] = await Promise.all([page.waitForEvent("download"), click("Tải DXF")]);
  assert.equal(saved.suggestedFilename(),"mat-cat-275.00.dxf");
  await click("A–A");
  await exact.locator('[data-kind=pier]').first().waitFor({state:"detached"});
  for (const width of [390,768,1440]) {
    await page.setViewportSize({width,height:width===390?844:900});
    assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth-innerWidth),0);
    await shot("cross-"+width);
  }
  // Chỉ đổi mã phiên bản trong phản hồi thử nghiệm, không sửa máy chủ.
  await page.route("**/api/drawing/projects/*/revisions", async route=>{
    const response=await route.fetch();
    const list=await response.json();
    await route.fulfill({response,json:list.map(r=>({...r,id:"revision-test"}))});
  });
  await go("235");
  await click("Mở A/B");
  await viewer.getByText(/khác phiên bản/).waitFor({timeout:10000});
  assert.equal(await station(),235);
  await shot("revision-refused");
  console.log("PASS cọc, lưu và mở A/B, từ chối khác phiên bản, ba khổ màn hình");
  if(webgl) {
    await click("3D kỹ thuật");
    await click("Cắt thử");
    const planes=()=>page.evaluate(()=>{
      const p=window.view.primitives;
      return Array.from({length:p.length},(_,i)=>p.get(i).clippingPlanes)
        .filter(c=>c?.enabled).map(c=>{
          const {normal:{x,y,z},distance}=c.get(0);
          return [x,y,z,distance];
        });
    });
    await page.waitForFunction(()=>{
      const p=window.view.primitives;
      return Array.from({length:p.length},(_,i)=>p.get(i)).filter(m=>m.clippingPlanes?.enabled).length===2;
    });
    await click("A–A");
    assert.equal(await direction.inputValue(),"back");
    const readings={};
    for (const d of ["back","forward","right","left","up","down"]) {
      await direction.selectOption(d);
      await page.waitForTimeout(250);
      const pair=await planes();
      assert.equal(pair.length,2);
      assert.deepEqual(pair[0],pair[1]);
      readings[d]=pair[0];
    }
    for(const [a,b] of [["back","forward"],["right","left"],["up","down"]])
      assert.ok(readings[a].every((n,i)=>Math.abs(n+readings[b][i])<1e-7));
    const [x,y]=readings.forward;
    assert.ok(Math.abs(x*x+y*y-1)<1e-7 && Math.abs(x*readings.right[0]+y*readings.right[1])<1e-7);
    assert.equal(readings.up[2],1);
    await click("B–B");
    assert.equal(await station(),292.5);
    assert.equal(await direction.inputValue(),"right");
    await shot("technical-b");
    await click("3D phối cảnh");
    await page.waitForTimeout(400);
    assert.deepEqual(await planes(),[]);
    await shot("perspective");
    console.log("PASS hai GLB, ba cặp hướng, phối cảnh không cắt",readings);
  }
  await page.keyboard.press("Escape");
};
