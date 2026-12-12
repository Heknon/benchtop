# UI review: RabbitMQ Lab

## Coverage

- **Screens:** home (course map), code lesson, console task, sandbox cluster, config lesson, query lesson, quiz, experiment, incident, stack page; after a run: code (graded), query (chart), lesson palette (Ctrl+K), stack drawer. No sign-in or admin screens: the lab runs in open auth mode.
- **Widths:** 390, 768, 1024, 1280, 1440 (after-run states: 390 and 1280)
- **Themes:** dark, light
- **Script:** `skills/interactive-course-builder/tools/screenshots.py` (matrix, the command is in the verification report) and `scripts/ui_states.js` (after-run states and keyboard checks)

## Rounds

### Round 1

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| home | all | hero copy still described the OpenTelemetry course | rewritten: lesson count, pika, a real three-node 3.13 cluster, graded on what the broker did |
| code, task | 390 | inline `code` in prose clipped at the column edge | prose code wraps (`overflow-wrap: anywhere`, `box-decoration-break: clone`); table first-column code stays on one line |
| query | 390 | "Try:" example chips overflowed in one row | chips wrap, left-aligned |
| experiment, incident | all | empty inspector and a Check button on drills, which have nothing to check | drill consoles render terminal-only |
| all lessons | all | breadcrumb repeated the pack title when the module had the same name | module crumb skipped when equal to the pack |
| task | 390 | console scrolled the whole page on every output line | the terminal scrolls itself; focus uses `preventScroll` |
| config | all | editor tab read `query.conf` | starter file named `rabbitmq.conf` (`.py` gives `main.py`) |
| sandbox | all | placeholder suggested an OpenTelemetry command | `rabbitmqctl cluster_status` |
| sidebar | 1024 and up | long lesson titles truncated with no way to read them | full title on hover (`title`), the link itself still works by keyboard |

### Round 2

| Screen | Width | Pattern | Fix |
|---|---|---|---|
| query | all | editor placeholder was an OpenTelemetry metric (`http_server_request_duration_seconds_count`) | `sum by (queue) (rabbitmq_detailed_queue_messages_ready)`; unused ES\|QL and LogsQL placeholders removed |
| query | all | the placeholder layer swallowed the first click into the editor in automation | not a user-facing bug (a person's click focuses the editor); the script clicks with `force` |

## Final pass

Overflow (`scrollWidth - innerWidth`) at every width and screen: 0 (100 matrix screenshots and 16 after-run states)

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
- [x] Keyboard: run, palette, Escape (Ctrl+Enter runs code: yes; Ctrl+K opens the palette and Escape closes it: yes; Tab shows an outline focus ring)
