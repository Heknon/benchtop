# Verification report: {{subject}}

Replace every `{{...}}` placeholder.

## Run

- **Date:** {{YYYY-MM-DD}}
- **Commit:** {{git sha}}
- **Components enabled:** {{list}}
- **Machine:** {{CPU / memory / OS}}

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `{{python tools/lint_artifacts.py && ...}}` | {{PASS / FAIL}} |
| Lessons | `{{scripts/test_lessons.py}}` | {{N/N solutions pass, N/N starters fail}} |
| Mistakes | `{{scripts/test_mistakes.py}}` | {{N/N mistakes fail, N/N alternatives pass}} |
| Quiz facts | `{{command}}` | {{N/N keys accepted through the API, N/N facts confirmed}} |
| Incidents | `{{scripts/test_incidents.py}}` | {{N/N evidence during fault, N/N fail when healthy, every wrong query rejected}} |
| Experiments | `{{scripts/test_experiments.py}}` | {{N/N ran to the end; every ratio inside one band (3 runs)}} |
| Multi-user | `{{procedure}}` | {{two users isolated; lesson fault expired after TTL}} |
| Platform tests | `{{pytest}}` | {{N passed}} |
| Packaging | `{{docker compose build && helm lint deploy/helm/benchtop && helm template ...}}` | {{PASS / FAIL}} |
| Air gap | `{{procedure}}` | {{PASS / FAIL}} |

## Lessons

| Lesson | Solution | Starter | Notes |
|---|---|---|---|
| {{track/lesson}} | {{PASS}} | {{FAILS as expected: which check}} | {{}} |

## Experiments

| Experiment | Outcome | Measured |
|---|---|---|
| {{track/experiment}} | {{held / rejected / aborted / band}} | {{the numbers, per run}} |

## Incidents

| Incident | Fault applied | Evidence during fault | Evidence when healthy | Start-time answer |
|---|---|---|---|---|
| {{track/incident}} | {{faults}} | {{PASS}} | {{FAILS as expected}} | {{within N s}} |

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| {{lesson or component}} | {{root cause}} | {{what changed; whether a check was loosened and why; which suites were rerun after it}} |

## Not verified

Write "Nothing" if empty.

| Item | Why not | How to verify |
|---|---|---|
| {{item}} | {{reason}} | {{steps}} |
