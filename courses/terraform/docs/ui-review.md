# UI review: Terraform Lab

## Coverage

- **Screens:** course map; a config lesson after a run (`core/variables`); a task lesson
  (`state/surgery`); a quiz lesson (`design/boundaries`); an incident (`terraform-incidents/stuck-lock`);
  an experiment after a finished run (`openshift/replace-downtime`); the stack page; the
  people (admin) page. The command palette and keyboard behaviour were checked in a browser
  script (below). Sign-in exists only in accounts mode; this pass ran in open mode.
- **Widths:** 390, 768, 1024, 1280, 1440
- **Themes:** dark, light
- **Script:** `python3 <skill>/tools/screenshots.py --base http://localhost:8010 --page map=/ --page config=/learn/core/variables --page task=/learn/state/surgery --page quiz=/learn/design/boundaries --page incident=/learn/incidents/stuck-lock --page experiment=/learn/openshift/replace-downtime --page stack=/stack --page admin=/admin --out course/screenshots`
  (Playwright, so overflow is measured). Final screenshots: `course/screenshots/` (80 images).

## Rounds

### Round 1

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| Course map, outline, lesson heading, previous/next | all | Backticks in titles shown literally (``Order without `depends_on` ``) | Titles render through `InlineCode`; plain text (`plainTitle`) in breadcrumbs, tooltips and the palette |
| Stack | 1024 | Mono values broken mid-word (`loca` / `l`) by `word-break: break-all` | `overflow-wrap: anywhere` on `.env-table`, `.kv` values and terminal commands |
| People | all | Copy named the wrong setting (`RABBIT_LAB_AUTH`, left over from the forked platform) | `TF_LAB_AUTH` |

### Round 2

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| Config and task lessons (editor loaded) | 1024–1440 | A screen of blank vertical scroll below the app: CodeMirror's tooltip host on `<body>` carries the theme classes, and the theme's `&` rule gave it `height: 100%` | Theme rule scoped to `&.cm-editor`; document height now equals the viewport |
| Lesson workbench | ≤ 1280 (container query) | Result tabs collapse to icons with the label `display: none`, leaving no accessible name or tooltip | `aria-label` and `title` on each tab |

### Round 3

Nothing found. Overflow 0 on all 80 screenshots.

Noted, not a defect: at 390 px the incident and quiz workbench is a fixed-height region with its
own scroll under the lesson text. Every element is reachable by scrolling; nothing is clipped.

## Final pass

Overflow (`scrollWidth - innerWidth`) at every width and screen: 0 (80 of 80 screenshots).

Keyboard and interaction, checked with Playwright on the running lab:
Ctrl+K opens the palette with focus in its input; Escape closes it; Tab moves through the top bar
with a 2 px solid outline on each control; Ctrl+Enter in the editor sends
`POST /api/lessons/core/variables/run` once the lesson is set up (and does nothing while Run is
disabled, before setup).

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
- [x] One primary button per view
- [x] Zero horizontal overflow at all widths
- [x] Focus rings visible; nothing hover-only
- [x] Keyboard: run, palette, Escape
