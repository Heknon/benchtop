// Phase 7: screenshots of interactive states the static screenshot tool can't reach,
// plus keyboard checks. Needs the lab running and Playwright (pre-installed here).
//
//   node courses/kafka/scripts/ui_states.js [base-url] [out-dir]
//
// Captures, in dark and light at 390 and 1280 px:
//   code-after-run      kafka-basics/first-records after Ctrl+Enter (the starter: checks fail)
//   topics-after-run    the same run's Topics tab
//   groups-after-run    the same run's Groups tab
//   java-after-run      kafka-streams/first-topology after Ctrl+Enter (a Streams program)
//   console-after-cmd   kafka-incidents/frozen-dashboard after one console command
//   palette             the command palette (Ctrl+K)
//   drawer              the scenario drawer
// and prints keyboard results: Ctrl+Enter runs, Ctrl+K opens the palette, Escape
// closes it, Tab shows a focus ring.
const { chromium } = require("playwright");
const base = process.argv[2] || "http://localhost:8000";
const out = process.argv[3] || "courses/kafka/docs/screenshots";

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

async function runAndWait(page, ms) {
  await page.locator(".cm-content").first().click({ force: true });
  await page.keyboard.press("Control+Enter");
  await page.waitForSelector(".run-status.ok, .run-status.err", { timeout: ms }).catch(() => {});
  await page.waitForTimeout(1500);
  // Leave the editor as a learner would see it: cursor at the top, no hover tooltip.
  await page.keyboard.press("Control+Home");
  await page.mouse.move(0, 0);
  await page.waitForTimeout(300);
}

async function tab(page, label) {
  // Workbench tabs are icon buttons with a title/aria-label; fall back to text.
  const t = page.locator(`[role=tab][aria-label*="${label}" i], [role=tab][title*="${label}" i], button[title*="${label}" i]`).first();
  if (await t.count()) await t.click().catch(() => {});
  else await page.getByRole("tab", { name: new RegExp(label, "i") }).first().click().catch(() => {});
  await page.waitForTimeout(700);
}

(async () => {
  const browser = await chromium.launch();
  const results = [];
  for (const theme of ["dark", "light"]) {
    for (const width of [390, 1280]) {
      const ctx = await browser.newContext({ viewport: { width, height: 900 } });
      await ctx.addInitScript((t) => localStorage.setItem("sl-theme", t), theme);
      const page = await ctx.newPage();
      const errors = [];
      page.on("pageerror", (e) => errors.push(e.message));
      const shot = async (name) => {
        await page.screenshot({ path: `${out}/${name}-${width}-${theme}.png`, fullPage: false });
        // A blank page (a render crash) would otherwise pass the overflow check.
        const text = await page.evaluate(() => document.body.innerText.trim().length);
        results.push({ name, width, theme, overflow: await overflow(page), blank: text < 50, errors: errors.splice(0) });
      };

      // Python code lesson after a run, then its cluster tabs.
      await page.goto(`${base}/learn/kafka-basics/first-records`, { waitUntil: "networkidle" });
      await runAndWait(page, 90000);
      if (width === 1280 && theme === "dark") {
        const ran = await page.locator(".run-status").count();
        console.log(`keyboard: Ctrl+Enter runs code: ${ran > 0 ? "yes" : "NO"}`);
      }
      await shot("code-after-run");
      await tab(page, "topic");
      await shot("topics-after-run");
      await tab(page, "group");
      await shot("groups-after-run");

      // Java (Kafka Streams) lesson after a run.
      await page.goto(`${base}/learn/kafka-streams/first-topology`, { waitUntil: "networkidle" });
      await runAndWait(page, 150000);
      await shot("java-after-run");

      // Incident console after one command.
      await page.goto(`${base}/learn/kafka-incidents/frozen-dashboard`, { waitUntil: "networkidle" });
      const input = page.locator('input[aria-label="Command"]').first();
      if (await input.count()) {
        await input.fill("kafka-consumer-groups.sh --describe --group dashboard");
        await input.press("Enter");
        await page.waitForTimeout(12000);
      }
      await shot("console-after-cmd");

      // Command palette, and Escape closes it.
      await page.goto(`${base}/c/kafka`, { waitUntil: "networkidle" });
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
      await page.waitForTimeout(1500);
      await shot("drawer");
      await ctx.close();
    }
  }
  await browser.close();
  console.log("\n| Screen | Width | Theme | Overflow (px) | Rendered | Page errors |\n|---|---|---|---|---|---|");
  for (const r of results) console.log(`| ${r.name} | ${r.width} | ${r.theme} | ${r.overflow} | ${r.blank ? "BLANK" : "yes"} | ${r.errors.join("; ") || "none"} |`);
  const bad = results.filter((r) => r.blank || r.errors.length || r.overflow > 0).length;
  console.log(`\n${results.length} screens, ${bad} with a problem`);
  process.exitCode = bad ? 1 : 0;
})();
