const assert = require("node:assert/strict");
const { mkdirSync } = require("node:fs");
const { join } = require("node:path");
const { chromium } = require(process.env.SCORING_BROWSER_PLAYWRIGHT);

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.SCORING_BROWSER_EXECUTABLE });
  const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
  const base = process.env.SCORING_TEST_URL;
  const url = base + "/score/calibration-review/" + process.env.SCORING_PROPOSAL;
  const output = process.env.SCORING_TEST_OUT;
  mkdirSync(output, { recursive: true });
  try {
    await page.goto(url);
    await page.locator("[name=username]").fill("hau");
    await page.locator("[name=password]").fill("test-hau");
    await page.locator("button[type=submit]").click();
    await page.goto(url);
    const slot = page.locator('[data-slot="0"]');
    await slot.locator("a").first().click();
    assert.ok(await page.locator("pre.source-code span").count());
    await page.screenshot({ path: join(output, "preview.png") });
    await page.getByRole("button", { name: "Duyệt", exact: true }).first().click();
    await slot.getByRole("link", { name: "Đổi bài" }).click();
    assert.equal(await slot.getByRole("button", { name: "Chọn bài này" }).count(), 3);
    await slot.getByRole("button", { name: "Chọn bài này" }).first().click();
    const create = page.getByRole("button", { name: "Tạo bộ hiệu chỉnh" });
    assert.equal(await create.isEnabled(), false);
    for (let index = 0; index < 8; index++) {
      await page.locator('[data-slot="' + index + '"]').getByRole("button", { name: "Duyệt", exact: true }).click();
    }
    assert.equal(await create.isEnabled(), true);
    await page.screenshot({ path: join(output, "approved.png") });
    const csrf = await page.locator('form[method=post] input[name=csrf_token]').first().inputValue();
    await create.click();
    await page.getByText("Đã tạo bộ · đề xuất đã khóa.").waitFor();
    const retry = await page.request.post(url, { form: { action: "create", csrf_token: csrf } });
    assert.equal(retry.status(), 200);
    await page.getByRole("link", { name: "Mở bộ hiệu chỉnh" }).click();
    await page.locator('a[href*="edge-"]').first().click();
    await page.waitForURL("**/template-agreement");
    await page.getByRole("heading", { name: "Thống nhất template" }).waitFor();
    await page.screenshot({ path: join(output, "template-agreement.png") });
    const agreement = page.url();
    await page.getByRole("button", { name: "Gửi đề xuất" }).click();
    const other = await browser.newPage();
    await other.goto(base + "/score/login");
    await other.locator("[name=username]").fill("khoi");
    await other.locator("[name=password]").fill("test-khoi");
    await other.locator("button[type=submit]").click();
    await other.goto(agreement);
    await other.getByRole("button", { name: "Xác nhận đề xuất" }).click();
    await other.getByText("Đã thống nhất với khoi.").waitFor();
    await page.goto(agreement.replace(/\/template-agreement$/, ""));
    for (const [criterion, condition] of [["B1", "B1-8"], ["B2", "B2-7"], ["B3", "B3-7"]]) {
      await page.locator("#tab-" + criterion).click();
      await page.locator("#" + condition).check();
    }
    const [saved] = await Promise.all([
      page.waitForResponse(response => response.request().method() === "POST" && response.url().includes("edge-")),
      page.getByRole("button", { name: "Lưu", exact: true }).click(),
    ]);
    assert.equal(saved.status(), 302);
    await page.getByText("Đủ điều kiện lưu.").waitFor();
    await page.screenshot({ path: join(output, "score-saved.png") });
  } finally {
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
