// Phase 7 race tests: the UI under 300–1500 ms of added API latency, sampled every 90 ms.
//
//   node courses/kafka/scripts/races.js [base-url]
//
// 1. complete-then-next: run the solution, see one "Lesson complete" toast, press Next;
//    the next lesson is not marked done.
// 2. reruns: solution → pass, then starter and Run pressed three times quickly; the goals
//    end matching the starter (a failing goal) and never go back to "All goals met".
// 3. navigation: rapid sidebar clicks, Back and Forward; the page ends on the lesson the
//    URL names, with that lesson's title and code.
// 4. draft: type, reload within the 800 ms save debounce; the edit survives.
// Exits non-zero if any test fails.
const { chromium } = require("playwright");
const fs = require("fs");
const path = require("path");

const base = process.argv[2] || "http://localhost:8000";
const lessons = path.resolve(__dirname, "../lessons");
const LESSON = "kafka-basics/first-records";
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const failures = [];
const check = (ok, what) => { console.log(`${ok ? "PASS" : "FAIL"} ${what}`); if (!ok) failures.push(what); };
const read = (id, f) => fs.readFileSync(path.join(lessons, id, f), "utf8");

async function setCode(page, code) {
  await page.locator(".cm-content").first().click({ force: true });
  await page.keyboard.press("Control+A");
  await page.keyboard.insertText(code);
}

async function goals(page) {
  return page.evaluate(() => {
    const g = document.querySelector("section.goals");
    if (!g) return null;
    return { head: g.querySelector(".goals-head")?.textContent ?? "", checking: g.getAttribute("aria-busy") === "true",
      states: [...g.querySelectorAll(".goal")].map((x) => (x.className.match(/\b(pass|fail|pending)\b/) || ["none"])[0]) };
  });
}

// Sample the goals every 90 ms until they stay settled (not checking, no run going) for `quiet` ms.
async function sampleUntilSettled(page, limit = 150000, quiet = 6000) {
  const samples = [];
  const t0 = Date.now();
  let lastChange = Date.now(), last = "";
  while (Date.now() - t0 < limit) {
    const g = await goals(page);
    const running = await page.locator(".run-status.running, .btn-primary .spinner").count();
    const key = JSON.stringify(g) + running;
    if (key !== last) { last = key; lastChange = Date.now(); }
    samples.push({ t: Date.now() - t0, ...g, running });
    if (g && !g.checking && !running && Date.now() - lastChange > quiet) break;
    await sleep(90);
  }
  return samples;
}

async function markNotDone(page, id) {
  await page.goto(`${base}/learn/${id}`, { waitUntil: "networkidle" });
  const b = page.getByRole("button", { name: /mark as not done/i });
  if (await b.count()) { await b.first().click(); await sleep(1500); }
}

const isDone = (page, id) => page.evaluate((id) => !!JSON.parse(localStorage.getItem("bt-progress") || "{}").completed?.[id], id);

(async () => {
  const browser = await chromium.launch();
  const ctx = await browser.newContext({ viewport: { width: 1280, height: 900 } });
  await ctx.route("**/api/**", async (route) => { await sleep(300 + Math.random() * 1200); await route.continue().catch(() => {}); });
  const page = await ctx.newPage();
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await page.addInitScript(() => {
    window.__toasts = [];
    const watch = () => new MutationObserver((ms) => { for (const m of ms) for (const n of m.addedNodes) if (n.classList?.contains("toast")) window.__toasts.push(n.textContent); })
      .observe(document.body, { childList: true, subtree: true });
    if (document.body) watch(); else document.addEventListener("DOMContentLoaded", watch);
  });

  // 1. Complete, then Next.
  await page.goto(`${base}/learn/${LESSON}`, { waitUntil: "networkidle" });
  const nextHref = await page.locator("nav.pager a.next, nav.pager a:last-child").last().getAttribute("href");
  const nextId = (nextHref || "").replace(/^\/learn\//, "");
  await markNotDone(page, nextId);
  await markNotDone(page, LESSON);
  await setCode(page, read(LESSON, "solution.py"));
  await page.keyboard.press("Control+Enter");
  const s1 = await sampleUntilSettled(page);
  const fin1 = s1[s1.length - 1];
  check(fin1 && fin1.states.length && fin1.states.every((s) => s === "pass"), `complete-then-next: the solution meets every goal (${fin1 && fin1.states})`);
  await page.locator("nav.pager a").last().click();
  await sleep(4000);
  const toasts = (await page.evaluate(() => window.__toasts)).filter((t) => /lesson complete/i.test(t));
  check(toasts.length === 1, `complete-then-next: one "Lesson complete" toast (${toasts.length})`);
  check(new URL(page.url()).pathname === `/learn/${nextId}`, `complete-then-next: Next opened ${nextId} (${new URL(page.url()).pathname})`);
  check(!(await isDone(page, nextId)), `complete-then-next: ${nextId} is not marked done`);
  check(await isDone(page, LESSON), `complete-then-next: ${LESSON} is marked done`);

  // 2. Reruns: pass, then fail with Run pressed repeatedly.
  await page.goto(`${base}/learn/${LESSON}`, { waitUntil: "networkidle" });
  await setCode(page, read(LESSON, "solution.py"));
  await page.keyboard.press("Control+Enter");
  await sampleUntilSettled(page);
  await setCode(page, read(LESSON, "starter.py"));
  for (let i = 0; i < 3; i++) { await page.keyboard.press("Control+Enter"); await sleep(250); }
  const s2 = await sampleUntilSettled(page, 200000, 8000);
  const fin2 = s2[s2.length - 1];
  check(fin2 && fin2.states.some((s) => s === "fail"), `reruns: the goals end matching the starter (${fin2 && fin2.states})`);
  const firstFail = s2.findIndex((s) => s.states && s.states.some((x) => x === "fail") && !s.checking);
  const backToPass = firstFail >= 0 && s2.slice(firstFail).some((s) => s.head && /all goals met/i.test(s.head));
  check(firstFail >= 0 && !backToPass, `reruns: once the starter's result shows, "All goals met" never comes back (${s2.length} samples)`);
  const blanks = s2.filter((s) => s.head === undefined || s.head === null).length;
  check(blanks === 0, `reruns: the goals card never disappears (${blanks} samples without it)`);
  await page.getByRole("button", { name: /^reset$/i }).first().click().catch(() => {});

  // 3. Rapid navigation.
  await page.goto(`${base}/learn/${LESSON}`, { waitUntil: "networkidle" });
  const links = page.locator("a.outline-lesson");
  const n = await links.count();
  for (let i = 0; i < 8; i++) { await links.nth((i * 5 + 3) % n).click({ noWaitAfter: true }).catch(() => {}); await sleep(120); }
  await page.goBack().catch(() => {});
  await sleep(150);
  await page.goForward().catch(() => {});
  await sleep(150);
  await page.goBack().catch(() => {});
  await sleep(8000);
  const id = new URL(page.url()).pathname.replace(/^\/learn\//, "");
  const title = (fs.readFileSync(path.join(lessons, id, "lesson.md"), "utf8").match(/^title:\s*(.+)$/m) || [])[1]?.replace(/^["']|["']$/g, "");
  const h1 = (await page.locator("h1").first().textContent().catch(() => "")) || "";
  check(title && h1.trim() === title.trim(), `navigation: the page shows the lesson its URL names (${id}: "${h1.trim()}")`);
  const starterFile = fs.readdirSync(path.join(lessons, id)).find((f) => f.startsWith("starter."));
  if (starterFile) {
    const firstLine = read(id, starterFile).split("\n").find((l) => l.trim()) || "";
    const editor = (await page.locator(".cm-content").first().innerText().catch(() => "")) || "";
    check(editor.includes(firstLine.trim()), `navigation: the editor holds ${id}'s code`);
  }

  // 4. Draft survives a reload inside the debounce.
  await page.goto(`${base}/learn/${LESSON}`, { waitUntil: "networkidle" });
  const marker = `# race-${Date.now()}`;
  await page.locator(".cm-content").first().click({ force: true });
  await page.keyboard.press("Control+End");
  await page.keyboard.insertText(`\n${marker}`);
  await sleep(300);
  await page.reload({ waitUntil: "networkidle" });
  await sleep(2000);
  const after = (await page.locator(".cm-content").first().innerText().catch(() => "")) || "";
  check(after.includes(marker), "draft: an edit made 300 ms before a reload survives it");
  await page.getByRole("button", { name: /^reset$/i }).first().click().catch(() => {});
  await sleep(1500);

  check(errors.length === 0, `no page errors (${errors.join("; ") || "none"})`);
  await browser.close();
  console.log(`\n${failures.length} failure(s)`);
  process.exitCode = failures.length ? 1 : 0;
})();
