# Phase 6: Verify

**Goal:** prove, by script, that the course works: every solution passes,
every starter and every realistic mistake fails, every incident's fault
produces its evidence, every number in a lesson was measured, and the platform
works multi-user, on Compose and on the OpenShift chart.

**Read:** everything so far, and [verification](../references/verification.md).

**Produce:** `docs/verification-report.md`, from
[`templates/verification-report.md`](../templates/verification-report.md),
plus the scripts that generated it in `scripts/`, committed with the course.

## Checklist

1. [ ] **Static checks:** `lint_artifacts.py`, `lint_lessons.py`,
   `check_sources.py`, `coverage.py` on `courses/<course>`, and
   `python3 -m benchtop validate`. All pass.
2. [ ] **Lesson suite** (`scripts/test_lessons.py`). For every gradable lesson,
   submit the solution (all checks must pass) and the starter (at least one
   check must fail), through the real platform API. Cover every grading path:
   task lessons graded by Verify build their object in the backend (a Grafana
   dashboard), verify, and delete it; query lessons that need a scenario state
   apply it and wait for the query's window first. Lessons whose solution
   needs a live value (a trace id, a timestamp) are listed and checked by
   hand, with notes.
3. [ ] **Mistake suite** (`scripts/test_mistakes.py`, `scripts/mistakes/`). For
   every gradable lesson, 2–3 realistic wrong answers (the mistakes newcomers
   make on that topic) and 1 equally valid alternative. Every mistake must fail
   with a message that names it, every alternative must pass. Include query
   mistakes (wrong window, raw counter, wrong quantile) and incident evidence
   mistakes.
4. [ ] **Quiz answers.** Submit every answer key through the API (a YAML
   boolean id is only caught this way). Check every factual claim against the
   real system, not the answer key: if a question says "checkout calls
   inventory and payments", query the system and confirm it. Check every
   success message and explanation that quotes a number against a measurement.
5. [ ] **Incident suite** (`scripts/test_incidents.py`). For each incident:
   reset, settle for the longest window in the evidence query, grade the
   known-good evidence on the healthy system (must fail), apply the timeline
   exactly as the drills engine does (each step at its own offset or delay),
   wait, grade the known-good evidence (must pass) and every listed wrong
   query (must fail). Then run the next incident: faults must not leak.
6. [ ] **Experiment runs** (`scripts/test_experiments.py`). Run each experiment
   to the end, at least three times for ratio questions. Record the measured
   numbers. Set ratio bands so every measured value sits well inside one
   band, and confirm the outcome question is graded from the actual result
   and that the explanation holds for every outcome seen.
7. [ ] **Thresholds from measurement.** Before fixing any threshold (an
   evidence gap, a band, a `count` range), measure the healthy noise and the
   faulty signal; make the fault strong enough that the signal is far above
   the noise, then put the threshold between them.
8. [ ] **Rerun after shared fixes.** After any change to the scenario, reset,
   controller or a check type, rerun every suite it can affect (experiments
   and incidents after a reset fix, all quiz facts after a scenario change)
   and say in the report what was rerun.
9. [ ] **Platform tests.** Unit tests for the engine's check types, the
   drills engine (including abort and cleanup), accounts (local and LDAP) and
   progress (also against the real database), the controller (both drivers,
   with fakes where no cluster exists), and any adapters.
10. [ ] **Multi-user.** Two accounts run the same lesson at once: neither sees
    the other's run, both are graded correctly. One injects a lesson fault: the
    other sees who did it, and it expires after the TTL.
11. [ ] **Packaging.** Build the images from clean; start with the default
    components; start with the optional components; `helm lint` and
    `helm template` the chart; if a cluster is available, install it with a
    random UID (`--set` nothing about users) and run the smoke lesson through
    the Route.
12. [ ] **Air-gap test.** Start the stack with outbound network blocked and
    repeat a few lessons ([air-gapped operation](../references/air-gapped.md)).
13. [ ] **Offline scripts.** Run the static tools and the lesson and incident
    suites with networking disabled: `unshare -rn bash -c 'python3 <skill>/tools/lo_up.py && ...'`.
    Anything that fails only offline is a defect.
14. [ ] **Report.** Fill the report: commands run, results with the measured
    numbers (not just PASS), failures fixed (with what was wrong), what was
    rerun after which fix, and an explicit **not verified** list with the reason
    for each.
15. [ ] **Automate.** Put steps 1, 2, 3, 5, 9 and 11 into CI.
16. [ ] **Go live.** Set `status: live` (or `beta`) in `course.yaml`; validate.

## Exit criteria

- Every row in the report is PASS, or appears in "not verified" with a reason.
- Zero failing lessons, zero passing mistakes, zero failing incidents.
- The CI configuration runs the same scripts.

## Common mistakes

- Marking something verified because the code "looks right".
- Fixing a failing lesson by loosening its check until anything passes.
- Testing incidents only during the fault, so a query that is always true passes.
- A harness that applies faults its own way (a fixed 20 s delay instead of the
  step's own), so it tests a timeline no learner ever sees.
- Setting a band edge at a round number the measurement sits on (0.2 when
  three runs gave 0.19 to 0.23).
- Fixing the reset and not rerunning the experiments that ran on the broken one.
