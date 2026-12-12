// Phase 7: screenshots of interactive states the static screenshot tool can't reach,
// plus keyboard checks. Needs the lab running and Playwright (pre-installed here).
//
//   node scripts/ui_states.js [base-url] [out-dir]
//
// Captures, in dark and light at 390 and 1280 px:
//   code-after-run      amqp/first-message after Ctrl+Enter (the starter: checks fail)
//   query-after-run     observing/queue-health after Ctrl+Enter
//   palette             the command palette (Ctrl+K)
//   drawer              the scenario drawer
// and prints keyboard results: Ctrl+Enter runs, Ctrl+K opens the palette, Escape
// closes it, Tab shows a focus ring.
const { chromium } = require("playwright");
const base = process.argv[2] || "http://localhost:8000";
const out = process.argv[3] || "course/screenshots";

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

(async () => {
  const browser = await chromium.launch();
  const results = [];
  for (const theme of ["dark", "light"]) {
    for (const width of [390, 1280]) {
      const ctx = await browser.newContext({ viewport: { width, height: 900 } });
      await ctx.addInitScript((t) => localStorage.setItem("sl-theme", t), theme);
      const page = await ctx.newPage();
      const shot = async (name) => {
        await page.screenshot({ path: `${out}/${name}-${width}-${theme}.png`, fullPage: false });
        results.push({ name, width, theme, overflow: await overflow(page) });
      };

      // Code lesson after a run.
      await page.goto(`${base}/learn/amqp/first-message`, { waitUntil: "networkidle" });
      await page.locator(".cm-content").first().click({ force: true });
      await page.keyboard.press("Control+Enter");
      await page.waitForSelector(".run-status.ok, .run-status.err", { timeout: 60000 }).catch(() => {});
      await page.waitForTimeout(1500);
      if (width === 1280 && theme === "dark") {
        const ran = await page.locator(".run-status").count();
        console.log(`keyboard: Ctrl+Enter runs code: ${ran > 0 ? "yes" : "NO"}`);
      }
      await shot("code-after-run");

      // Query lesson after a run.
      await page.goto(`${base}/learn/observing/queue-health`, { waitUntil: "networkidle" });
      await page.locator(".cm-content").first().click({ force: true });
      await page.keyboard.press("Control+Enter");
      await page.waitForTimeout(3000);
      await shot("query-after-run");

      // Command palette, and Escape closes it.
      await page.goto(`${base}/`, { waitUntil: "networkidle" });
      await page.keyboard.press("Control+k");
      await page.waitForTimeout(400);
      await shot("palette");
      if (width === 1280 && theme === "dark") {
        const open = await page.locator("[role=dialog]").count();
        await page.keyboard.press("Escape");
        await page.waitForTimeout(300);
        const closed = (await page.locator("[role=dialog]").count()) === 0;
        console.log(`keyboard: Ctrl+K opens palette: ${open ? "yes" : "NO"}; Escape closes it: ${closed ? "yes" : "NO"}`);
        await page.keyboard.press("Tab");
        await page.keyboard.press("Tab");
        const ring = await page.evaluate(() => {
          const el = document.activeElement;
          if (!el || el === document.body) return "nothing focused";
          const s = getComputedStyle(el);
          return s.outlineStyle !== "none" && s.outlineWidth !== "0px" ? "outline" : s.boxShadow !== "none" ? "box-shadow" : "NONE";
        });
        console.log(`keyboard: focus ring after Tab: ${ring}`);
      } else {
        await page.keyboard.press("Escape");
      }

      // Scenario drawer.
      await page.getByRole("button", { name: /scenario/i }).first().click().catch(() => {});
      await page.waitForTimeout(800);
      await shot("drawer");
      await ctx.close();
    }
  }
  await browser.close();
  console.log("\n| Screen | Width | Theme | Overflow (px) |\n|---|---|---|---|");
  for (const r of results) console.log(`| ${r.name} | ${r.width} | ${r.theme} | ${r.overflow} |`);
})();
