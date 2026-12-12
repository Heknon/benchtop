# Phase 5: Write the lessons

**Goal:** every lesson in `outline.md` exists as a content folder in
`lessons/<pack>/`: prose, starter, solution and checks, all built on real
artifacts of the target system, and the course's paths resolve against them.

**Read:** `docs/outline.md`, `docs/adapter.md`, `docs/platform.md`,
[lesson format](../references/lesson-format.md), [check patterns](../references/check-patterns.md).

**Produce:** one `pack.yaml` per track and one folder per lesson
([`templates/lesson/`](../templates/lesson)).

## For each lesson, in outline order

1. [ ] **Open the cited sources** listed for the lesson in the outline. Read
   them. The lesson's code, config and names come from there.
2. [ ] **Write the solution first.** Run it against the platform. Note what it
   produces, with numbers: these become the checks' bounds and the prose's
   claims.
3. [ ] **Write the checks** from what the solution produces, using the
   patterns. Each check:
   - observes behaviour, not source text
   - has a title phrased as a goal ("`checkout` carries `app.user.id`")
   - fails with a message that says what was seen, without giving away the fix
   - is tolerant of equivalent correct answers (different variable names,
     ordering, `rate` or `increase`, a different but equivalent query)
   - rejects the 2–3 mistakes newcomers make on this topic, by name, even when
     they land within tolerance on today's data
   - judges the effect, not a value the learner can't derive (where the values
     landed in the buckets, not one exact bucket list)
   - requires what the prompt names: "over the last 15 minutes" means a 15m
     window is checked, not just a value that happens to match
   - has a `success` line whose numbers match what the solution measured
     *Why:* "p95 under 100 ms" on a scenario whose live p95 is 240 ms tells a
     learner who got it right that they got it wrong
4. [ ] **Write the starter** by breaking the solution in the way the lesson
   teaches: leave a `TODO` where the learner works. The starter must run
   without crashing, and must fail at least one check with a useful message.
5. [ ] **Write the prose,** following [lesson format: prose](../references/lesson-format.md#prose-rules):
   - open with the problem the idea solves, as the learner would meet it
     (what you see without it), before naming the mechanism
   - the idea, with a minimal snippet and, where it helps, a small diagram
     (at most 62 columns) taken from the real system
   - every term used in a table or snippet explained once in the text
   - `## Common traps` for the mistakes the checks catch, when there are any
   - `## Try it`: exactly what to change; then `### What to look for`: what a
     correct result looks like, without the answer
   - at most one callout, only where it adds something
   No filler, no "In this lesson we will", no emoji, no marketing tone.
6. [ ] **Fill the front matter:** title, summary, kind, minutes, concepts,
   `assumes`, `sources` (real paths), `hints` (2–3, from where to look to what
   to compare; never the answer itself, no `Answer:` hint), and `checks`.
7. [ ] **Write the questions** (quiz, experiment, incident) by the rules in
   [lesson format: questions](../references/lesson-format.md#questions):
   quote `yes`/`no` ids, distractors a knowledgeable person might pick,
   options of similar length, no answer in the prompt, title, prose, table or
   scenario screen, typed answers with an `accept` list, explanations that hold
   for every outcome the lab can produce.
8. [ ] **Run it.** Starter fails, solution passes, through the real platform.
   Submit each quiz answer key through the API, not by reading the YAML. Fix
   the lesson, not the check, unless the check is wrong.

## Incident lessons, additionally

- [ ] The brief (the lesson's prose) states only the symptom, never the cause.
      Don't quote the faulty code, name the mechanism, or single out the
      faulty component (list several suspects, or none). The page banner,
      scenario drawer and stats don't name it either until the lesson is done.
- [ ] The fault timeline starts healthy, and the fault step's `at` is a range
      (`at: {min: 150, max: 420}`) drawn per run. *Why:* with a fixed offset,
      the moment the learner pressed Start is always within tolerance.
- [ ] Questions: start time (graded against the real fault start, ±60 s; the
      start is never sent to the browser, a correct answer reveals it), root
      cause, mechanism, and an evidence query or command graded against live
      data.
- [ ] The evidence question bounds its value on both sides, or lists
      `must_match` and named `mistakes`, so the wrong method fails: p50 for a
      tail problem, raw counters, `count()`, a sum over every service.
- [ ] Progressive hints, from "where to look" to "what to compare".

## Packs and paths

- [ ] `pack.yaml` per track: its id is the track id (unique across courses),
      every lesson folder is listed in exactly one module.
- [ ] `paths.yaml` still resolves: `python <skill>/tools/lint_lessons.py courses/<course>`
      prints each path's hours from the real `minutes`; check them against the
      audience. A lesson moved or renamed is renamed in the paths too.

## Exit criteria

- `python <skill>/tools/lint_lessons.py courses/<course>`,
  `python <skill>/tools/check_sources.py courses/<course> [--repo <target>]` and
  `python <skill>/tools/coverage.py courses/<course>` pass.
- `cd server && BENCHTOP_COURSES_DIR=../courses python3 -m benchtop validate` passes.
- Every lesson in the outline exists; nothing extra exists that isn't in the outline (update the outline first).
- Each lesson has been run at least once with its solution and its starter.

## Common mistakes

- Copying a generic example from a tutorial instead of the target's own code.
- Starter code that crashes. The learner should see a clear failing check, not a stack trace.
- Checks that only accept the reference solution's exact wording.
- A quiz whose right option is the only plausible one, or the longest one.
- Rewriting prose and touching front matter by accident: a prose pass leaves
  checks, answer keys, starters and solutions byte for byte, and the lesson
  suite is rerun after it.
