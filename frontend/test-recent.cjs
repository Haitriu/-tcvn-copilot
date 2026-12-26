// Chạy với Vite :5173 và Playwright đã cài ở e2e/. Không cần backend.
const assert = require("node:assert/strict");
const { chromium } = require("../e2e/node_modules/playwright");

(async () => {
  const origin = "http://127.0.0.1:5173";
  const browser = await chromium.launch({ executablePath: process.env.E2E_CHROMIUM,
    args: ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader"] });
  try {
    const page = await browser.newPage({ serviceWorkers: "block" });
    const offsets = [];
    const blocked = [];
    const item = { id: "sample", name: "Tuyến mẫu đã lưu", owner_id: 7, last_run_status: "succeeded" };
    await page.route(/^https?:/, route => {
      const url = new URL(route.request().url());
      if (url.origin === "https://tile.openstreetmap.org") {
        const body = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGO4dOc6AAUJAoY3hQNyAAAAAElFTkSuQmCC", "base64");
        return route.fulfill({ contentType: "image/png", body, headers: { "Access-Control-Allow-Origin": "*" } });
      }
      if (url.origin !== origin) { blocked.push(url.origin); return route.abort(); }
      if (!url.pathname.startsWith("/api/")) return route.continue();
      const reply = json => route.fulfill({ json });
      switch (url.pathname) {
        case "/api/auth/me": return reply({ id: 7, username: "tester", role: "contributor", can_curate: true });
        case "/api/ai/status": return reply({ source: null, message: null, used_percent: null });
        case "/api/drawing/projects": {
          const offset = Number(url.searchParams.get("offset") || 0);
          offsets.push(offset);
          if (offset) return reply({ items: [item], limit: 20, offset, total: 21 });
          const items = Array.from({ length: 19 }, (_, n) => ({ ...item, id: "private-" + n, name: "Dự án tài khoản khác", owner_id: 8 }));
          items.push({ ...item, id: "pending", name: "Tuyến đang chờ", last_run_status: "queued" });
          return reply({ items, limit: 20, offset: 0, total: 21 });
        }
        case "/api/drawing/projects/sample/model": return reply({
          model: { project: { design_speed_kmh: 100, road_class: "cao_toc", terrain: "dong_bang" }, source: { warnings: [] }, alignment: { start_station: 0, horizontal: [], vertical: [] }, typical_sections: [] },
          centerline: { type: "LineString", coordinates: [[105.82, 21.00, 0], [105.821, 21.001, 0]] },
          km_posts: [], advisories: [],
        });
        case "/api/drawing/projects/sample/violations": return reply([]);
        case "/api/drawing/projects/sample/coverage":
          return reply({ mode: "verified", conclusion: "partial",
            outcomes: ["pass","fail","not_applicable","insufficient_data","error"].map((state,i)=>({
              status:state, rule_id:"TEST-"+i, reason:"Lý do "+i, findings:i===1?1:0,
            })) });
        case "/api/drawing/projects/sample/legal": return reply({ at_date: "2026-01-01", source: null, text_items: 0, cited: [],
          rule_basis: [], conclusion: "no_basis", message: "Chưa đủ căn cứ", not_checked: [] });
        case "/api/drawing/projects/sample/infra/bridge":
          return reply({ bridges: [], placed: false, declaration: null, road_changed: false, note: null });
        case "/api/drawing/clearance-presets": return reply([]);
        case "/api/drawing/projects/sample/supplement":
          return reply({ revision: "r1", missing: [], length_m: 100, current: null });
        default: blocked.push(url.pathname); return route.abort();
      }
    });
    await page.addInitScript(() => localStorage.setItem("access", "fake-test-session"));
    await page.goto(origin);
    await page.getByRole("button", { name: "Duyệt bản vẽ" }).click();
    await page.getByRole("heading", { name: "Dự án gần đây" }).waitFor({ timeout: 10000 });
    for (let round = 0; round < 2; round += 1) {
      await page.getByText("Tuyến đang chờ").waitFor();
      assert.equal(await page.getByText("Dự án tài khoản khác").count(), 0);
      assert.equal(await page.getByRole("button", { name: "Mở kết quả" }).count(), 0);
      await page.getByRole("button", { name: "Xem thêm" }).click();
      await page.getByRole("button", { name: "Mở kết quả" }).click();
      await page.getByTestId("drawing-viewer").waitFor();
      const coverage = page.getByTestId("drawing-coverage");
      await coverage.getByText("Chỉ luật đã xác minh", {exact:true}).waitFor({timeout:7000});
      assert.match(await coverage.innerText(),/Kết quả một phần/);
      assert.doesNotMatch(await coverage.innerText(),/đạt toàn tuyến/i);
      for (const label of ["Không thấy vi phạm","Có phát hiện","Không áp dụng","Thiếu dữ liệu","Lỗi"])
        assert.equal(await coverage.getByRole("row").getByText(label,{exact:true}).count(),1);
      assert.match(await coverage.innerText(),/Lý do 4/);
      assert.match(await page.locator(".drawing > .drawing-heading").innerText(), /Tuyến mẫu đã lưu/);
      assert.doesNotMatch(await page.locator(".drawing > .drawing-heading").innerText(), /Hà Nam/);
      assert.deepEqual([...new Set(offsets)], [0, 20]);
      offsets.length = 0;
      if (!round) {
        await page.reload();
        await page.getByRole("button", { name: "Duyệt bản vẽ" }).click();
      }
    }
    assert.deepEqual(blocked, []);
    console.log("PASS: phân trang, dự án cùng tài khoản, mở lại sau khi tải trang.");
  } finally {
    await browser.close();
  }
})().catch(error => { console.error(error); process.exitCode = 1; });
