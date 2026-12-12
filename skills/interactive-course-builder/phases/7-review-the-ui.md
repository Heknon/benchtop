# Phase 7: Review the UI

**Goal:** a clean, purposeful interface that works on phones, tablets and
desktops, free of AI-slop patterns, and that never shows a stale or wrong
result while runs, navigation and drafts race each other.

**Read:** [UI rules](../references/ui-rules.md); its checklist is complete, so
no further research is needed (web search is allowed if `environment.md` lists
it, but the checklist is what the review is judged against). Have the site running with
real data: some progress, a lesson that has been run, a finished experiment.

**Produce:** `docs/ui-review.md` from [`templates/ui-review.md`](../templates/ui-review.md)
(findings, fixes, final pass) and screenshots in `docs/screenshots/`.

## Checklist

1. [ ] **Screenshot every screen** at **390, 768, 1024, 1280 and 1440 px** wide, in
   dark and light themes: the catalog, the course page with its paths, each
   lesson kind's page (after a run), the stack page, any drawer or palette,
   sign-in, admin pages. Use
   `python <skill>/tools/screenshots.py --base <url> --page name=/path ... --course courses/<course>`;
   it uses a locally installed Playwright or Chromium and never downloads one. If
   `environment.md` lists no browser, record phase 7 as not verified.
2. [ ] **Screenshot after-run states** with a script that clicks through: a
   graded code run, a query with its chart, a finished experiment, the palette
   open. Initial page loads hide most layout bugs.
3. [ ] **Measure overflow.** `screenshots.py` prints
   `scrollWidth - innerWidth` per screenshot (with Playwright). Anything above 0
   is a defect. With only the Chromium fallback, overflow isn't measured: check
   each screenshot for clipped content and say so in `ui-review.md`.
4. [ ] **Run the deslop checklist** in [UI rules](../references/ui-rules.md)
   against every screen. Write each finding as: screen, pattern, fix.
5. [ ] **Hunt leftovers.** Search the course's screens for another course's
   names: placeholders, example queries, hero text, console hints.
6. [ ] **Race tests.** Script these against the running site with 300–1500 ms
   of added server latency, sampling the UI every 80–100 ms
   ([UI rules: state under latency](../references/ui-rules.md#state-under-latency)):
   - Run pressed repeatedly, and pass → fail → quick reruns: the goals always
     end matching the code in the editor, and never flicker between results.
   - Rapid next / previous / back / sidebar clicks: the page always ends on
     the lesson the URL names, with that lesson's code.
   - Completing a lesson, then Next: one toast, and the next lesson is not
     marked done.
   - Typing, then reloading within the save debounce: the edit survives.
7. [ ] **Fix and re-shoot.** Repeat steps 1–6 until a full pass finds nothing.
   Usually this takes two or three rounds.
8. [ ] **Check text.** Every label is sentence case, every empty state is one
   line, there is no repeated explanatory subtitle, and no marketing copy.
9. [ ] **Check interaction.** Keyboard: run with ⌘/Ctrl+Enter, palette with
   ⌘/Ctrl+K, ⌘/Ctrl+S syncs the draft instead of saving the page, visible
   focus rings, Escape closes overlays. Touch: no hover-only information.
10. [ ] **Record the final pass** in `ui-review.md`: the widths and themes
    covered, zero overflow, the race tests and their result, and the checklist
    with every item ticked.

## Exit criteria

- The final round finds no deslop violations, no overflow at any width, and no
  race-test failure.
- Screenshots of the final state are committed.
- `python <skill>/tools/lint_artifacts.py courses/<course>/docs/ui-review.md` passes.
