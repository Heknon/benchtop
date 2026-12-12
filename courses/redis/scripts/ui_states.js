// Phase 7: screenshots of states the static screenshot tool can't reach, plus
// keyboard checks and page/console errors. Needs the lab running (open auth)
// and Playwright (pre-installed here).
//
//   node scripts/ui_states.js [base-url] [out-dir]
//
// In dark and light at 390 and 1280 px:
//   code-after-run / commands / keys   redis-foundations/first-keys after Ctrl+Enter (the solution)
//   cluster-topology                   redis-scale/slots after a run, Topology tab
//   sites-topology                     redis-multisite/active-locks after a run, Topology tab
//   incident-console                   an incident page with a console command run (INFO memory)
//   palette, drawer                    the command palette and the scenario drawer
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const base = process.argv[2] || "http://localhost:8000";
const out = process.argv[3] || path.join(__dirname, "..", "docs", "screenshots");
const lessons = path.join(__dirname, "..", "lessons");
const solution = (id) => fs.readFileSync(path.join(lessons, id, "solution.py"), "utf8");

async function overflow(page) {
  return page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
}

async function runWith(page, lesson, code) {
  // Load the solution as the learner's saved draft, then run it with Ctrl+Enter.
  await page.goto(`${base}/c/redis`, { waitUntil: "domcontentloaded" });
  await page.evaluate(([id, c]) => {
    localStorage.setItem(`bt-draft:${id}`, c);
    localStorage.setItem(`bt-draft-pending:${id}`, "1");
  }, [lesson, code]);
  await page.goto(`${base}/learn/${lesson}`, { waitUntil: "networkidle" });
  await page.locator(".cm-line").first().click({ position: { x: 4, y: 4 } });
  await page.keyboard.press("Control+Enter");
  await page.waitForSelector(".run-status.ok, .run-status.err", { timeout: 180000 }).catch(() => {});
  await page.waitForTimeout(1500);
}

async function tab(page, name) {
  await page.locator('[role=tab]', { hasText: name }).first().click().catch(() => {});
  await page.waitForTimeout(700);
}

(async () => {
  const browser = await chromium.launch();
  const results = [];
  const errors = [];
  for (const theme of ["dark", "light"]) {
    for (const width of [390, 1280]) {
      const ctx = await browser.newContext({ viewport: { width, height: 900 }, colorScheme: theme });
      await ctx.addInitScript((t) => localStorage.setItem("sl-theme", t), theme);
      const page = await ctx.newPage();
      page.on("pageerror", (e) => errors.push(`${width}/${theme} pageerror: ${e.message}`));
      page.on("console", (m) => { if (m.type() === "error") errors.push(`${width}/${theme} console: ${m.text()}`); });
      const shot = async (name) => {
        await page.screenshot({ path: `${out}/${name}-${width}-${theme}.png`, fullPage: false });
        results.push({ name, width, theme, overflow: await overflow(page) });
      };

      await runWith(page, "redis-foundations/first-keys", solution("redis-foundations/first-keys"));
      if (width === 1280 && theme === "dark") {
        const ok = await page.locator(".run-status.ok").count();
        console.log(`keyboard: Ctrl+Enter runs code: ${ok ? "yes (passed)" : "ran: " + (await page.locator(".run-status").count())}`);
      }
      await shot("code-after-run");
      await tab(page, "Commands");
      await shot("commands");
      await tab(page, "Keys");
      await shot("keys");

      await runWith(page, "redis-scale/slots", solution("redis-scale/slots"));
      await tab(page, "Topology");
      await shot("cluster-topology");

      await runWith(page, "redis-multisite/active-locks", solution("redis-multisite/active-locks"));
      await tab(page, "Topology");
      await shot("sites-topology");

      await page.goto(`${base}/learn/redis-incidents/logged-out`, { waitUntil: "networkidle" });
      const cmd = page.getByLabel("Command").first();
      if (await cmd.count()) {
        await cmd.fill("INFO memory");
        await cmd.press("Enter");
        await page.waitForTimeout(2000);
      }
      await shot("incident-console");

      await page.goto(`${base}/c/redis`, { waitUntil: "networkidle" });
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
      await page.getByRole("button", { name: /scenario/i }).first().click().catch(() => {});
      await page.waitForTimeout(800);
      await shot("drawer");
      await ctx.close();
    }
  }
  await browser.close();
  console.log("\n| Screen | Width | Theme | Overflow (px) |\n|---|---|---|---|");
  for (const r of results) console.log(`| ${r.name} | ${r.width} | ${r.theme} | ${r.overflow} |`);
  console.log(`\npage/console errors: ${errors.length ? "\n" + errors.join("\n") : "none"}`);
})();
