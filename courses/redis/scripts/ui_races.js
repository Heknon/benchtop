// Phase 7 race tests: drive the Redis lesson page with 300-1500 ms of added
// latency on every /api request and sample the UI every 90 ms.
//
//   node scripts/ui_races.js [base-url]      (open auth; Playwright pre-installed)
//
// 1. pass -> fail rerun: Run the solution, replace it with the starter mid-run and Run
//    again. "All goals met" must never show, and the goals must end failing.
// 2. Run pressed three times quickly: the goals end matching the code (the solution).
// 3. Rapid next/previous: the page ends on the lesson the URL names, with its starter.
// 4. Complete, then Next: at most one toast, and the next lesson is not marked done.
// 5. Type, then reload within the save debounce: the edit survives.
const fs = require("fs");
const path = require("path");
const { chromium } = require("playwright");
const base = process.argv[2] || "http://localhost:8000";
const lessons = path.join(__dirname, "..", "lessons");
const read = (id, f) => fs.readFileSync(path.join(lessons, id, f), "utf8");
const title = (id) => /^title:\s*(.+)$/m.exec(read(id, "lesson.md"))[1].replace(/^["']|["']$/g, "");
const LESSON = "redis-foundations/first-keys";

const results = [];
const transitions = (seen) => seen.filter((x, i) => i === 0 || x.head !== seen[i - 1].head || x.status !== seen[i - 1].status)
  .map((x) => `${x.head || "-"} [${x.status || "-"}]`).join(" -> ");
const report = (name, ok, detail) => { results.push({ name, ok, detail }); console.log(`${ok ? "PASS" : "FAIL"}  ${name}: ${detail}`); };

async function sampler(page) {
  const seen = [];
  let on = true;
  (async () => {
    while (on) {
      seen.push(await page.evaluate(() => ({
        head: document.querySelector(".goals-head")?.childNodes[0]?.textContent ?? "",
        status: document.querySelector(".run-status")?.textContent ?? "",
        toasts: document.querySelectorAll(".toast").length,
        url: location.pathname,
      })).catch(() => ({})));
      await new Promise((r) => setTimeout(r, 90));
    }
  })();
  return { seen, stop: () => { on = false; } };
}

async function setDraft(page, id, code) {
  await page.evaluate(([i, c]) => { localStorage.setItem(`bt-draft:${i}`, c); localStorage.setItem(`bt-draft-pending:${i}`, "1"); }, [id, code]);
}

async function editorText(page) {
  return page.evaluate(() => [...document.querySelectorAll(".cm-editor .cm-line")].map((l) => l.textContent).join("\n"));
}

async function settled(page, ms = 120000) {
  const end = Date.now() + ms;
  // First see the new run start (a spinner), so the previous run's status doesn't count.
  await page.waitForSelector(".run-status .spinner", { timeout: 5000 }).catch(() => {});
  while (Date.now() < end) {
    const s = await page.evaluate(() => ({
      busy: !!document.querySelector(".run-status .spinner") || document.querySelector(".goals")?.getAttribute("aria-busy") === "true",
      done: !!document.querySelector(".run-status.ok, .run-status.err"),
    }));
    if (s.done && !s.busy) return true;
    await page.waitForTimeout(250);
  }
  return false;
}

async function replaceCode(page, code) {
  await page.locator(".cm-line").first().click({ position: { x: 4, y: 4 } });
  await page.keyboard.press("Control+a");
  await page.keyboard.insertText(code);
}

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route("**/api/**", async (route) => {
    await new Promise((r) => setTimeout(r, 300 + Math.random() * 1200));
    await route.continue().catch(() => {});
  });
  const page = await ctx.newPage();
  const solution = read(LESSON, "solution.py");
  const starter = read(LESSON, "starter.py");

  // Start clean: this lesson not done, no drafts.
  await page.goto(`${base}/c/redis`, { waitUntil: "domcontentloaded" });
  await page.evaluate(async (id) => {
    localStorage.clear();
    await fetch("/api/progress", { method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ lessons: [id, "redis-foundations/expiry"], state: null }) });
  }, LESSON);

  // 1. pass -> fail
  await setDraft(page, LESSON, solution);
  await page.goto(`${base}/learn/${LESSON}`, { waitUntil: "networkidle" });
  let s = await sampler(page);
  await page.locator(".cm-line").first().click({ position: { x: 4, y: 4 } });
  await page.keyboard.press("Control+Enter");
  await page.waitForTimeout(600);
  await replaceCode(page, starter);
  await page.keyboard.press("Control+Enter");
  await settled(page);
  await page.waitForTimeout(3000);
  s.stop();
  const metAt = s.seen.filter((x) => x.head === "All goals met").length;
  const last = s.seen[s.seen.length - 1];
  report("pass -> fail rerun", metAt === 0 && last.head === "Goals", `final "${last.head}", "All goals met" in ${metAt}/${s.seen.length} samples`);
  if (metAt || last.head !== "Goals") console.log("   " + transitions(s.seen));

  // 2. Run x3 with the solution
  await replaceCode(page, solution);
  s = await sampler(page);
  for (let i = 0; i < 3; i++) { await page.keyboard.press("Control+Enter"); await page.waitForTimeout(150); }
  const t2 = Date.now();
  const ok2 = await settled(page);
  console.log(`   settled: ${ok2} after ${((Date.now() - t2) / 1000).toFixed(1)} s`);
  await page.waitForTimeout(3000);
  s.stop();
  const heads = s.seen.map((x) => x.head);
  const lastHead = heads[heads.length - 1];
  const flips = heads.filter((h, i) => i && h !== heads[i - 1] && h !== "Checking…" && heads[i - 1] !== "Checking…").length;
  report("Run pressed three times", lastHead === "All goals met" && flips === 0, `final "${lastHead}", ${flips} flips between results`);
  if (lastHead !== "All goals met" || flips) console.log("   " + transitions(s.seen));

  // 4. complete, then Next
  s = await sampler(page);
  await page.locator(".pager .next").click();
  await page.waitForTimeout(4000);
  s.stop();
  const maxToasts = Math.max(...s.seen.map((x) => x.toasts || 0));
  const prog = await page.evaluate(async () => (await fetch("/api/progress")).json());
  const done = prog.completed || {};
  const nextDone = !!done["redis-foundations/expiry"];
  const thisDone = !!done[LESSON];
  report("complete, then Next", maxToasts <= 1 && !nextDone && thisDone, `max ${maxToasts} toast(s) at once; ${LESSON} done: ${thisDone}; next marked done: ${nextDone}`);

  // 3. rapid next/previous
  await page.goto(`${base}/learn/redis-foundations/expiry`, { waitUntil: "networkidle" });
  for (const dir of ["next", "next", "next", "prev", "next", "next", "prev"]) {
    await page.locator(`.pager .${dir}`).click({ timeout: 5000 }).catch(() => {});
    await page.waitForTimeout(120);
  }
  await page.waitForTimeout(5000);
  const url = new URL(page.url()).pathname.replace("/learn/", "");
  const h1 = (await page.locator("h1").first().textContent()).trim();
  const code = await editorText(page);
  const starterLine = read(url, "starter.py").split("\n").find((l) => l.trim().length > 12 && !l.startsWith("#")) || "";
  report("rapid next/previous", h1 === title(url) && code.includes(starterLine.trim()), `URL ${url}, heading "${h1}", editor has its starter: ${code.includes(starterLine.trim())}`);

  // 5. type, reload inside the debounce
  const marker = `# draft-marker-${Date.now()}`;
  await page.locator(".cm-line").first().click({ position: { x: 4, y: 4 } });
  await page.keyboard.press("Control+Home");
  await page.keyboard.insertText(marker + "\n");
  await page.waitForTimeout(200);
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForTimeout(1500);
  const kept = (await editorText(page)).includes(marker);
  report("reload inside the save debounce", kept, kept ? "the edit survived" : "the edit was lost");
  await page.evaluate((id) => { localStorage.removeItem(`bt-draft:${id}`); localStorage.removeItem(`bt-draft-pending:${id}`); fetch(`/api/drafts/${id}`, { method: "DELETE" }); }, url);

  await browser.close();
  const bad = results.filter((r) => !r.ok).length;
  console.log(`\n${results.length} race test(s), ${bad} failing`);
  process.exit(bad ? 1 : 0);
})();
