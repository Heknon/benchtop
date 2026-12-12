# Verification

"Verified" means a script ran it and it passed. Anything else is "not
verified", and the report says why.

## Suites

| Suite | Passes when | How |
|---|---|---|
| Static | artifacts complete, lessons well-formed, sources real, coverage complete, course and paths valid | `tools/lint_artifacts.py`, `tools/lint_lessons.py`, `tools/check_sources.py`, `tools/coverage.py` on `courses/<course>`; `python -m benchtop validate` |
| Lessons | every solution passes all checks; every starter fails at least one | submit both through the real platform API and read the graded result (`courses/<course>/scripts/test_lessons.py`) |
| Mistakes | every realistic wrong answer fails with a message naming it; every valid alternative passes | `scripts/test_mistakes.py` over `scripts/mistakes/` (code files and a queries YAML) |
| Quizzes | every answer key is accepted through the API; every fact is true of the real system | submit each key; for each factual question, a query or command that confirms it; record it in the report |
| Incidents | the evidence passes during the fault, fails on a healthy system, and every listed wrong query fails during the fault | reset, settle, grade (healthy); apply the timeline as the engine does; wait; grade the right and wrong answers (`scripts/test_incidents.py`) |
| Experiments | each runs to the end; the outcome question is graded from the real result; every measured ratio sits inside one band | start through the API, poll until done, answer the outcome question; three runs for ratio questions |
| Platform | check engine, timeline engine (including abort and cleanup), accounts (local and LDAP), controller drivers, adapters | unit tests (`server/tests/`); accounts tests also against the real database |
| Multi-user | two accounts run the same lesson concurrently without seeing each other; a lesson fault expires after the TTL | scripted with two sessions |
| Packaging | clean image build; start with defaults; start with optional components; chart lint and render; install under a random UID if a cluster exists | CI jobs |
| Air gap | tools, suites and the stack work with the network blocked | `unshare -rn` for scripts, an internal Compose network for the stack; see [air-gapped](air-gapped.md) |
| UI | no horizontal overflow at 390/768/1024/1280/1440; deslop checklist clean; race tests pass | screenshot script and race scripts ([phase 7](../phases/7-review-the-ui.md)) |

## Rules

- **Run against the real thing.** Mocks are for unit tests of the platform,
  not for lessons.
- **Test both directions.** A check that passes on the solution proves nothing
  if it also passes on the starter, or on a healthy system for incidents.
- **Seed and margin.** Probabilistic lessons (sampling, load) use seeded data
  and ranges wide enough to pass every time. Run the suite three times before
  trusting it.
- **Manual items are explicit.** A lesson whose solution needs a live value
  (for example a trace id) is marked `manual_solution: true`, skipped by the
  suite, checked by hand, and listed in the report with the evidence.
- **Fix the cause.** When a lesson fails verification, fix the lesson or the
  platform. Loosen a check only when it was wrong, and say so in the report.
- **Re-verify after changes to shared parts.** A change to the scenario (for
  example a service gets slower) can silently change quiz answers. Re-run the
  quiz-fact checks too. After a reset or controller fix, rerun every
  experiment and incident that ran on the old one, and say so in the report.
  *Why:* the RabbitMQ reset bug had deleted queues during earlier runs; every
  experiment number recorded before the fix was suspect.
- **Test realistic wrong answers, not just the starter.** The starter is one
  mistake the author chose. Write the 2–3 mistakes newcomers actually make
  and grade them. *Why:* 31 lessons of one course passed a realistic mistake
  on every goal while their starters failed correctly.
- **The harness drives the system exactly as the platform does.** Same step
  offsets and delays, same reset, same scenario staging, same grading path
  (Verify for task lessons, the scenario state a query lesson needs). *Why:* a
  harness that applied an incident's fault after a fixed 20 s instead of the
  step's own delay measured a gap that was there before the fault; one that
  never called Verify reported Grafana lessons as "nothing to do".
- **Settle before the baseline.** Wait for the longest window in the evidence
  query (plus a margin) after a reset, or the previous drill's fault is still
  inside the rate window and the "healthy" sample isn't.
- **Run incidents back to back.** Each one starts from the previous one's
  reset; a fault or state that survives the reset shows up as a wrong baseline.

## Thresholds and bands

Measure first, then set the number. Never the other way round.

1. Measure the healthy value and its noise (several samples, the same window
   the check uses), and the faulty value, on the lab's real hardware.
2. Make the fault strong enough that the signal is far above the noise; then
   put the threshold between them. *Why:* a "lost messages" gap of 100 was
   inside the normal difference between two consumers; pausing the consumer
   longer gave about 4800 lost against a threshold of 1000.
3. For ratio or band questions, run three times and move the band edges away
   from every measured value. *Why:* 100 KB messages measured 0.19× to 0.23×
   of 1 KB throughput, with a band edge at 0.2: the right answer depended on
   the run.
4. Record the measured numbers in the report row ("40.0 → 33.5 → 38.1 msg/s"),
   not just PASS, so a later change that moves them is visible.

## Report

Use [`templates/verification-report.md`](../templates/verification-report.md).
It must contain the exact commands, the date, the platform version (commit),
totals, every failure found and how it was fixed, and the not-verified list.
