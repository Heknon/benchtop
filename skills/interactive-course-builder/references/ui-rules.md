# UI rules

The UI is a tool for learning, not a landing page. Every element must help
someone do the current exercise or find the next one.

## Layout

- **Catalog:** one row or card per course with its tagline, level, status
  and hours; planned courses show their outline, not an empty page.
- **Course page:** one line of plain purpose, progress plus a single "Continue:
  <next lesson>" button, the recommended paths (title, audience, hours), a
  one-line status strip for the running components, then packs → modules →
  lessons. A lesson row shows state, title and minutes, and the kind only when
  it isn't the default.
- **Lesson page:** outline sidebar (collapsible); the lesson pane (title, a
  one-line meta row, goals with live status, prose, hints, previous/next); the
  workbench (editor plus result panel). The panes are resizable, and stack
  vertically below 860 px.
- **Workbench:** a toolbar (file tabs, status, Reset, Run with the shortcut) and
  a result panel with tabs (console, observations by type, environment).
  Panel internals adapt to the panel's own width (container queries), not the
  viewport's.
- **Empty states:** one quiet line ("No spans yet."), no icon or paragraph.
- **Drills:** an experiment or incident page shows its console and timeline,
  not an empty inspector and a Check button it has no use for.
- **Terminals and consoles** scroll themselves, never the page; focus them with
  `preventScroll`. *Why:* every output line scrolled the whole page on a phone.
- **Popovers, tooltips and completion docs** render at page level, so a pane's
  `overflow` cannot clip them.
- **Prose** wraps inline code (`overflow-wrap: anywhere`) so a long name can't
  push a 390 px page sideways; code in a table's first column stays on one line.
- **Per-course strings:** editor placeholders, example queries, hero text and
  console hints come from the course. Search for the names of the course you
  copied from before every review.

## Answers stay hidden

- The scenario drawer, its map, stats and sliders don't reveal which component
  a lesson's fault is on until that lesson is done (offer "Show anyway").
- The lesson banner, page title and breadcrumbs don't name the faulty service.
- An incident's real start time is never in an API response before a correct
  answer; nor is any answer key.

*Why:* the drawer outlined the faulty service in red and the banner named it,
so incidents were solved by reading the screen, not the telemetry.

## State under latency

Every one of these was a shipped bug, found only by scripting the action with
added server latency and sampling the UI every 80–100 ms.

- **Runs.** Tag every request, stream and poll with a run generation and drop
  anything from an older one. Count as running from the moment Run is pressed;
  a press while the program executes queues and starts with the latest code; a
  new run replaces one still collecting results. *Why:* a second Run started a
  parallel run whose stream wrote into the same goals; they flickered and once
  settled on "All goals met" with failing code in the editor.
- **Between runs,** keep the previous goals up, dimmed, as "Checking…" until new
  results arrive, and keep the inspector's previous data until new data lands.
  Don't blank the goals, flash a "completed before" banner, or bounce tabs (the
  result tab follows only the first run, or switches to the console on failure).
- **Settle fast.** End collection after ~2 s with no new data rather than a
  fixed maximum, and make the scenario export often enough for that.
- **Navigation.** One request per route change; drop responses from earlier
  ones; clear stale data; only dedupe identical poll ticks. Cache lessons,
  prefetch previous and next, render cached lessons synchronously. *Why:* rapid
  next/previous ended on the wrong lesson in 7 of 8 bursts: the URL said one
  lesson, the page showed another lesson's code.
- **Polls** never overlap and pause in hidden tabs. *Why:* overlapping polls
  used up the browser's six connections per host and stalled navigation.
- **Completion.** Grade completion only when the loaded lesson matches the URL;
  announce it once per visit; never stack identical toasts; "Mark as not done"
  clears it. *Why:* one completion toasted six times, and pressing Next marked
  the next lesson done with the previous lesson's results.
- **Drafts.** Save as you type (debounced) to the server and locally; a local
  edit the server hasn't confirmed wins on load and is re-sent; flush on
  `pagehide` and `visibilitychange` with `keepalive`; Ctrl/Cmd+S syncs instead
  of saving the page. Show a muted "edited" label (changed from the starter),
  not a dot that reads as "unsaved". *Why:* a reload inside the debounce lost
  the edit.
- **Editor:** indentation per language (4 spaces for Python, 2 for YAML).
  *Why:* a 2-space default made Enter inside a Python block an IndentationError.

## Visual system

- **Typography:** a deliberate pair, such as IBM Plex Sans + Plex Mono, not a
  default single font everywhere. Body 14–15 px; prose 15 px at a line height of
  about 1.7; headings weight 600.
- **Colour:** neutral surfaces, one accent for primary actions and success, and
  fixed colours for each kind of thing in the domain (for example trace /
  metric / log), used consistently. Dark and light themes from tokens.
- **Radii by role:** inputs 3 px, buttons 5 px, panels 8 px. Not one radius everywhere.
- **Depth:** borders, not shadows. Shadows only for floating layers (popover, palette, drawer).
- **Motion:** only on state change, 100–200 ms, ease-out. No decorative animation.
- **Icons:** one SVG icon set, one stroke width. Never emoji.

## Deslop checklist

Run this on every screen in phase 7. Each item is a defect.

**Copy**
- [ ] A subtitle or explanatory line under a heading that restates the heading
- [ ] Eyebrow labels (small uppercase, letter-spaced text above headings)
- [ ] Marketing taglines or slogans ("Learn X by doing Y", "supercharge", "unlock", "seamless", "journey")
- [ ] Badges announcing what the product is ("Interactive course" with a sparkle icon)
- [ ] Title Case on labels and buttons (use sentence case)
- [ ] Throat-clearing intros ("In this lesson we will...", "Welcome to...")
- [ ] Empty states with an icon, a title *and* a paragraph
- [ ] Repeating the same information in two places on one screen
- [ ] Round fake numbers or placeholder names (John Doe, Acme)

**Visual**
- [ ] Gradient text, especially purple-to-blue
- [ ] Rows of identical icon-topped cards
- [ ] Initials in coloured circles or squares standing in for logos or avatars
- [ ] Glow halos, neon shadows, glassmorphism
- [ ] Heavy drop shadows on flat cards
- [ ] Emoji as icons or decoration
- [ ] The same border radius on every element
- [ ] Decorative flow diagrams or chips that carry no information
- [ ] More than one primary button in a view

**Behaviour and responsiveness**
- [ ] Horizontal scroll at any of 390, 768, 1024, 1280 or 1440 px
- [ ] Hover-only information (no focus or tap equivalent)
- [ ] Missing focus rings
- [ ] Spinners where the layout could show the incoming shape
- [ ] Text truncated with no way to see it (missing `title` or expansion)
- [ ] Results that flicker, blank or switch tabs between runs
- [ ] A page showing a different lesson than its URL
- [ ] The faulty component or an answer visible before the learner answers
- [ ] Strings left over from another course (placeholders, examples, hero)
- [ ] Generated diagrams whose labels collide when one node has several edges

## What good looks like

- The first thing on the course map is what to do next.
- Every check's failure message is readable in the goals list without opening anything.
- A finished experiment shows its chart with the limits and the fault window,
  and one sentence saying whether the hypothesis held.
