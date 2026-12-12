# UI review: S3 & Object Storage

## Coverage

- **Screens:** course map, code lesson (`s3-basics/first-object`), lifecycle code lesson (`s3-versions/first-rule`), quiz (`s3-design/layout-quiz`), incident (`s3-incidents/vanishing-documents`). After a run: graded checklist, Console, Requests and Buckets tabs for `s3-basics/first-object` and `s3-versions/enable-versioning`; the incident investigation console with a command run (`thumbnails-stalled`); the Scenario drawer.
- **Widths:** 390, 768, 1024, 1280, 1440 (after-run states: 1440)
- **Themes:** dark, light
- **Script:** `skills/interactive-course-builder/tools/screenshots.py` (50 screenshots in `docs/screenshots/`, overflow in `docs/screenshots/overflow.json`) and a Playwright script for the after-run states that also collects page and console errors.

## Rounds

### Round 1

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| code, after a run | all | the Requests and Buckets tabs sometimes showed the previous state: the event stream closed when the status turned done, before the last request records and the final bucket snapshot arrived | `useRun` closes the stream on the `end` event only |
| quiz, incident | all | seven option labels were cut off at a comma (an unquoted comma in a YAML flow mapping splits the label into an extra key) | every option label quoted; a scan of the course finds no remaining unquoted comma in a label |

### Round 2

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| all lessons | 390 | the breadcrumb wraps to two lines when the pack, module and lesson titles are long | not changed: it wraps cleanly with no overflow, and the same breadcrumb component serves every course |
| header | all | the stack indicator reads "1 down" in this environment | not a UI bug: Grafana does not run in the local verification setup. Where Grafana runs, it is not counted down |

## Final pass

Overflow (`scrollWidth - innerWidth`) at every width and screen: 0 (50 matrix screenshots and 10 after-run states). Page errors and console errors during the after-run script: none.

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
- [x] Keyboard: Ctrl+Enter runs code; Ctrl+K opens the lesson palette and Escape closes it; Enter runs a console command
