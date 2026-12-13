# UI review: Redis

## Coverage

- **Screens:** catalog, course page with its five paths, a path page (`architect`), the stack page, code lessons on three topologies (`redis-foundations/first-keys` standalone, `redis-scale/slots` cluster, `redis-multisite/active-locks` two sites), a quiz (`redis-scale/quiz`) and an incident (`redis-incidents/logged-out`). After a run: graded goals with the Console, Commands, Keys and Topology tabs (standalone, cluster, sites); the incident investigation console with a command run; the command palette; the scenario drawer.
- **Widths:** 390, 768, 1024, 1280, 1440 (after-run states: 390 and 1280)
- **Themes:** dark, light
- **Scripts:** `skills/interactive-course-builder/tools/screenshots.py` (90 matrix screenshots, overflow in `docs/screenshots/overflow.json`), `scripts/ui_states.js` (after-run states, keyboard checks, page and console errors), `scripts/ui_races.js` (race tests).
- **Race tests:** pass → fail rerun, Run pressed three times, completion then Next, rapid next/previous (seven clicks 120 ms apart), reload inside the draft debounce. Every `/api` request delayed by 300–1500 ms (random), UI sampled every 90 ms. Final: 5/5 pass on three consecutive runs.

## Rounds

### Round 1

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| code, after a run (pass → fail) | all | Under latency, a rerun queued while the first run executed showed the first run's "All goals met" for about 0.7 s, for code no longer in the editor | while a rerun is queued or starting, the goals show "Checking…" over the previous results (`CodeWorkbench.tsx`) |
| code, after Run | all | From the press until the server answered (up to 1.5 s under latency) the status still showed the previous run's "Exited 0" | the status shows "Starting Redis…" from the press (`useRun` exposes `starting`) |
| sites topology | 390 | the cross-site sync summary was one line of raw JSON (`stats: {"shipped": ...}`, the last 50 conflicts) and was clipped | a key/value table (link, counters, shipped, applied, merged, conflicts, backlog) and a Key / Kept / Dropped table of the last 20 dropped writes |
| Commands, Keys, Topology tabs | all | two- and three-line empty states | one line each |
| Topology tab | all | an explanatory sentence repeated above the table on every run | removed; the line reads `Topology: cluster` |
| catalog | all | the hero named the OpenTelemetry Collector and RabbitMQ cluster on a deployment serving only Redis (left over from the first courses) | the hero says what every course shares and counts the courses it serves |
| incident console | all | the intro repeated the header ("read-only redis-cli") before the useful part | one line: where commands go, the `@replica`/`@sentinel` prefixes, `help` |

### Round 2

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| code | 390 | in the full-page screenshot the line numbers sit above the code lines | not a defect: CodeMirror measures lines only once the editor is in view. Scrolled into view, the gutter lines up (checked with an element screenshot) |
| code, after a run | all | the code was scrolled a few characters to the right | not a defect: the screenshot script force-clicked the middle of the content, which sits past the visible edge, so the editor scrolled to the caret. A real click does not; the script now clicks the first line |
| header | all | the stack indicator reads "2 down" and the backend link shows a red dot | not a UI bug: VictoriaMetrics and Grafana do not run in the local UI setup |
| Commands tab | 390 | the table is wider than the panel | it scrolls inside its panel; page overflow stays 0 |

## Final pass

Overflow (`scrollWidth - innerWidth`) at every width and screen: 0 (90 matrix screenshots and 32 after-run states). Page errors and console errors during the after-run script: none. Keyboard: Ctrl+Enter runs the code, Ctrl+K opens the palette and Escape closes it, Tab shows a focus outline.

- [x] No subtitle restating a heading
- [x] No eyebrow labels
- [x] No marketing copy or taglines
- [x] No self-describing badges
- [x] Sentence case everywhere
- [x] One-line empty states
- [x] No gradient text, glows or glassmorphism
- [x] No icon-topped card grids or initials avatars
- [x] No emoji
- [x] Radii vary by role; borders, not shadows
- [x] One primary button per view (Run on code lessons, Start incident on incidents)
- [x] Zero horizontal overflow at all widths
- [x] Focus rings visible; nothing hover-only
- [x] Keyboard: run, palette, Escape, Ctrl/Cmd+S syncs the draft
- [x] No flicker, blanking or tab bouncing between runs
- [x] The page always shows the lesson its URL names
- [x] No answer or faulty component visible before answering
- [x] No strings from another course
