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
      const score = base + "/score/" + process.env.SCORING_TEST_SET + "/" + id;
      await hau.goto(score);
      await hau.waitForURL(score + "/template-agreement");
      await hau.locator("#ranges").fill("1");
      const single = process.env.SCORING_TEST_MODE === "single";
      if (single) {
        const confirm = hau.getByRole("button", { name: "Xác nhận template" });
        const reopen = hau.getByRole("button", { name: "Mở lại template" });
        await confirm.click();
        await hau.getByText("Đã thống nhất với hau.").waitFor();
        await reopen.click();
        await confirm.waitFor();
        await khoi.goto(score);
        await khoi.waitForURL(score + "/template-agreement");
        assert.equal(await khoi.getByRole("button", { name: "Xác nhận template" }).count(), 0);
        await confirm.click();
        await hau.getByText("Đã thống nhất với hau.").waitFor();
        await khoi.goto(score);
        await khoi.waitForURL(score);
        const sharedMask = khoi.locator("#code-view .template-band.confirmed");
        await sharedMask.waitFor();
        assert.equal(await sharedMask.evaluate(band => getComputedStyle(band).backgroundColor), "rgb(236, 238, 237)");
        assert.equal(await khoi.getByRole("button", { name: "Hủy xác nhận" }).count(), 0);
        await khoi.screenshot({ path: join(output, language + "-shared-mask.png") });
        await khoi.goto(score + "/template-agreement");
        assert.equal(await khoi.getByRole("button", { name: "Mở lại template" }).count(), 0);
      } else {
        await hau.getByRole("button", { name: "Gửi đề xuất" }).click();
        assert.equal(await hau.getByRole("button", { name: "Xác nhận đề xuất" }).count(), 0);
        await khoi.goto(score);
        await khoi.getByRole("button", { name: "Xác nhận đề xuất" }).click();
        await khoi.getByText("Đã thống nhất với khoi.").waitFor();
        await khoi.screenshot({ path: join(output, language + "-template.png") });
      }
      await hau.goto(score);
      await hau.locator("#tab-B1").click();
      await hau.locator("#B1-4").check();
      const pin = hau.locator('[data-target="B1-4"]');
      await pin.click();
      await hau.locator('#code-view [data-line="2"].line-number').click();
      await pin.click();
      await hau.locator('#code-view [data-line="3"].line-number').click();
      await hau.locator('[data-condition="B1-4"] .condition-lines').getByText(/2 bản/).waitFor();
      await hau.screenshot({ path: join(output, language + "-repeat.png") });
      await hau.locator("#tab-B3").click();
      await hau.locator("#B3-7").check();
      await hau.locator("#tab-B2").click();
      const save = hau.getByRole("button", { name: "Lưu", exact: true });
      assert.equal(await save.isEnabled(), false);
      const defect = hau.locator("#B2-block-2");
      await hau.getByRole("button", { name: /Che tên có sẵn/ }).first().click();
      assert.equal(await defect.isChecked(), false);
      await defect.check();
      assert.equal(await save.isEnabled(), false);
      await hau.locator('[data-target="B2-block-2"]').click();
      await hau.locator('#code-view [data-line="2"].line-number').click();
      assert.equal(await save.isEnabled(), true);
      assert.equal(await hau.locator('#workspace-splitter').count(), 1);
      assert.equal(await hau.locator('#manual-template').isVisible(), false);
      assert.equal(await hau.getByRole("button", {name: "Hủy xác nhận"}).count(), 0);
      const colored = await hau.locator("#code-view .code-cell span span").evaluateAll(tokens =>
        new Set(tokens.map(token => getComputedStyle(token).color)).size > 1);
      assert.equal(colored, true);
      assert.ok(await hau.locator("#text-B2-1 strong").count());
      const posts = [];
      const track = request => { if (request.method() === "POST") posts.push(request); };
      hau.on("request", track);
      await hau.locator(".source-scroll").focus();
      await hau.keyboard.press("Enter");
      assert.equal(posts.length, 0);
      hau.off("request", track);
      const [saved] = await Promise.all([
        hau.waitForResponse(response => response.request().method() === "POST" && response.url().startsWith(score)),
        save.click(),
      ]);
      assert.equal(saved.status(), 302);
      await hau.goto(score);
      await hau.locator("#tab-B2").click();
      assert.equal(await defect.isChecked(), true);
      await hau.locator('#code-view .template-band').waitFor();
      await hau.screenshot({ path: join(output, language + "-score.png") });
      if (single) {
        await hau.goto(score + "/template-agreement");
        assert.equal(await hau.getByRole("button", { name: "Mở lại template" }).count(), 0);
      }
    }
  } finally {
    await browser.close();
  }
}

main().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
