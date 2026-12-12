# UI review: Apache Kafka for application developers

## Coverage

- **Screens:**
  - **Static pass:** catalog, course page with paths, path page, stack route, admin, and one lesson of each kind: Python code, Java (Streams), config (Connect JSON), quiz, task (console), experiment and incident.
  - **After-run states:** a code lesson's run, its Topics and Groups tabs, a Streams run, the incident console after a command, the command palette and the scenario drawer.
- **Widths:** static pass at 390, 768, 1024, 1280 and 1440; after-run states at 390 and 1280.
- **Themes:** dark, light
- **Scripts:**
  - `skills/interactive-course-builder/tools/screenshots.py` (static pages, 120 shots);
  - `courses/kafka/scripts/ui_states.js` (after-run states and keyboard, 28 shots; results in [ui-states-results.md](ui-states-results.md));
  - `courses/kafka/scripts/races.js` (race tests).
- **Race tests** (`races.js`): every API request delayed 300–1500 ms at random, the goals card sampled every 90 ms. All 12 checks pass:
  - **Complete, then Next:** one "Lesson complete" toast; the next lesson is not marked done.
  - **Pass, then the starter with Run pressed three times quickly:** the goals end on the starter's result (`fail, fail, pass`), "All goals met" never comes back across 288 samples, and the goals card never disappears.
  - **Eight rapid sidebar clicks, Back, Forward, Back:** the page ends on the lesson its URL names, with that lesson's title and code.
  - **An edit 300 ms before a reload** (inside the 800 ms save debounce) survives.
  - No page errors.

## Rounds

### Round 1

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| Lesson pages (top bar) | 1024, 1280 | Breadcrumb segments wrapped to two lines and pushed the bar taller | Segments truncate with an ellipsis (`max-width: 22ch`); the stack pill and search button never wrap |
| Code workbench | all | The Topics, Groups, Sink and Env tabs were icons with no name for screen readers or tooltips | `aria-label` and `title` on each tab |
| Kafka console | all | Placeholder text was a generic "help" | The lesson's first example command |

### Round 2

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| Code and Streams lessons after Run | all | The page went blank as soon as a run started (render crash: `cluster.groups` undefined) | `useRun` fills in missing lists. `ui_states.js` now fails on a blank screen or a page error; the overflow check alone had passed the blank page. |
| Experiment and incident pages | all | Your own experiment, running on another lesson, read "You is running …"; "The shop is shared" in every course | "You are running …"; "The scenario is shared" |
| Incident console header | 390 | The console's description wrapped to three lines out of its 42 px bar, over the questions | One line with an ellipsis |
| Course page, top bar, menu, palette | all | "The lab & plugins" linked to `/c/kafka/stack`, which redirects back to the course page (Kafka has no stack page) | Those links appear only for engines that have a stack page (`hasStackPage`) |

### Round 3

The after-run states and the race tests found nothing new. After round 2, the static pass was re-shot (120 shots: 0 overflow, 0 blank) and the incident and course pages checked again.

## Final pass

Overflow (`scrollWidth - innerWidth`) at every width and screen: **0** (120 static shots and 28 after-run shots). No screenshot is blank (luminance range checked on all 148).

- [x] No subtitle restating a heading
- [x] No eyebrow labels
- [x] No marketing copy or taglines (the course summary says what the course covers and for whom)
- [x] No self-describing badges (path cards carry a level: Beginner, Intermediate, Advanced)
- [x] Sentence case everywhere
- [x] One-line empty states
- [x] No gradient text, glows or glassmorphism
- [x] No icon-topped card grids or initials avatars (path cards have a small, muted icon beside the title)
- [x] No emoji
- [x] Radii vary by role; borders, not shadows
- [x] One primary button per view (Run, Start experiment, Start incident, or the course page's Start)
- [x] Zero horizontal overflow at all widths
- [x] Focus rings visible (Tab gives an outline); nothing hover-only
- [x] Keyboard: Ctrl+Enter runs, Ctrl+K opens the palette, Escape closes it (all scripted in `ui_states.js`); Ctrl+S is bound to the draft sync in the editor but was not scripted
- [x] No flicker, blanking or tab bouncing between runs (race test 2)
- [x] The page always shows the lesson its URL names (race test 3)
- [x] No answer or faulty component visible before answering: incident pages name symptoms and where to look, not the faulty service; experiment value questions show bands, not the measured number
- [x] No strings from another course (the shared activity banner said "the shop"; fixed)

## Not reviewed

| Item | Why not |
|---|---|
| Sign-in page and the admin people list in accounts mode | The lab ran in open mode for the screenshots; they are shared Benchtop pages reviewed with the earlier courses |
| Grafana Explore links | Grafana was not running in this environment |
