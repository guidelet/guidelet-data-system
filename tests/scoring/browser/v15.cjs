const assert = require("node:assert/strict");
const { mkdirSync } = require("node:fs");
const { join } = require("node:path");
const { chromium } = require(process.env.SCORING_BROWSER_PLAYWRIGHT);

async function main() {
  const browser = await chromium.launch({ executablePath: process.env.SCORING_BROWSER_EXECUTABLE });
  const base = process.env.SCORING_TEST_URL;
  const output = process.env.SCORING_TEST_OUT;
  mkdirSync(output, { recursive: true });
  try {
    async function login(name) {
      const context = await browser.newContext({ viewport: { width: 1440, height: 1000 }, deviceScaleFactor: 2 });
      const page = await context.newPage();
      await page.goto(base + "/score/login");
      await page.locator("[name=username]").fill(name);
      await page.locator("[name=password]").fill("test-" + name);
      await page.locator("button[type=submit]").click();
      await page.waitForURL(base + "/score/");
      return page;
    }
    const hau = await login("hau");
    const khoi = await login("khoi");
    for (const [language, id] of Object.entries(JSON.parse(process.env.SCORING_TEST_IDS))) {
      const score = base + "/score/CAL-D-v1/" + id;
      await hau.goto(score);
      await hau.waitForURL(score + "/template-agreement");
      await hau.locator("#ranges").fill("1");
      await hau.getByRole("button", { name: "Gửi đề xuất" }).click();
      assert.equal(await hau.getByRole("button", { name: "Xác nhận đề xuất" }).count(), 0);
      await khoi.goto(score);
      await khoi.getByRole("button", { name: "Xác nhận đề xuất" }).click();
      await khoi.getByText("Đã thống nhất với khoi.").waitFor();
      await khoi.screenshot({ path: join(output, language + "-template.png") });
      await hau.goto(score);
      const defect = hau.locator("[name=B2-block-2]");
      const hint = hau.locator("a.notice").filter({ hasText: "Che tên có sẵn" }).first();
      await hint.click();
      assert.equal(await defect.isChecked(), false);
      await defect.check();
      await hau.getByRole("button", { name: "Lưu", exact: true }).click();
      await hau.getByRole("alert").filter({ hasText: "cần dòng bằng chứng" }).waitFor();
      await hau.locator("#B2-block-2-lines").fill("2");
      const [saved] = await Promise.all([
        hau.waitForResponse(response => response.request().method() === "POST" && response.url() === score),
        hau.getByRole("button", { name: "Lưu", exact: true }).click(),
      ]);
      assert.equal(saved.status(), 302);
      await hau.goto(score);
      assert.equal(await defect.isChecked(), true);
      assert.equal(await hau.locator(".template-line").count(), 1);
      await hau.screenshot({ path: join(output, language + "-score.png") });
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
