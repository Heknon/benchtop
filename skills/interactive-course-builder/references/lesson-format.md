# Lesson format

A lesson is a folder. The platform discovers it through its pack's
`pack.yaml`. Everything a lesson needs is in its folder.

```text
courses/<course>/lessons/<pack>/
  pack.yaml
  <lesson-slug>/
    lesson.md        front matter + Markdown prose
    starter.<ext>    what the learner starts from (runs, but fails a check)
    solution.<ext>   the reference answer (passes every check; never sent to the browser)
    traffic.<ext>    optional: fixed input the learner's work processes (read-only)
```

## Track manifest: `pack.yaml`

A pack is one track of the outline. Its id is the folder name and must be
unique across **every** course on the site: lesson ids are `<pack>/<slug>`
everywhere (progress, paths, URLs), so two courses with an `incidents` pack
collide. `lint_lessons.py courses` checks it.

```yaml
id: operating            # lesson ids are "<id>/<lesson-slug>"; unique site-wide
title: Operating it in production
description: One or two plain sentences.
order: 20
requires:                # optional: the track is shown as locked without these
  components: [postgres]
modules:
  - id: pools
    title: Connection pools
    assumes: [SQL basics]              # shown, so people can decide to skip
    lessons: [pool-sizing, pool-exhaustion]
```

## Lesson front matter

```yaml
---
title: Pool exhaustion                     # sentence case, names the idea
summary: Find why requests queue when every connection is busy.
kind: code          # code | config | query | quiz | task | experiment | incident
minutes: 8
concepts: [connection-pool, saturation]    # ids from concept-map.md
assumes: [Connection pool sizing]          # what you should know already
sources:                                   # REQUIRED: real artifacts in the target system
  - src/db/pool.py#Pool.acquire
  - config/defaults.yaml#database.pool_size
runtime:                                   # code/config lessons; how the runner executes it
  timeout: 20                              #   seconds before the run is killed
  args: ["deploy", "--dry-run"]            #   command-line arguments for the learner's program
  env: {POOL_SIZE: "2"}                    #   extra environment variables for this lesson
hints:                                     # 2-3, from "where to look" to nearly the answer
  - Look at how long requests wait before they get a connection.
  - "`pool_wait_seconds` is a histogram per pool."
checks: [...]                              # see check-patterns.md
---
```

Kind-specific blocks:

| Kind | Extra front matter |
|---|---|
| `query` | `query: {backend, language, range_s, examples: [{label, query}]}` |
| `quiz` | `quiz: {questions: [...]}` (see Questions below) |
| `task` | `tools: [<links to the UI>]`, checks of type `backend` verified through an API |
| `config` | `filename`, plus `traffic.*` that runs through the learner's config (the `otel` engine calls this kind `collector`) |
| `experiment` | `experiment: {hypothesis, steady_state: {query, threshold, abort_at, direction}, baseline_s, inject, duration_s, recovery_s}`, plus `quiz: {questions: [...]}` |
| `incident` | `incident: {duration_s, timeline: [{at, set, load, fault: true}]}`, plus `quiz: {questions: [...]}`; the fault step's `at` is a range, `{min: 150, max: 420}`, drawn per run |

## Prose rules

- **Intuition first.** Open with the problem as the learner would meet it:
  what you see without the idea ("graph a raw counter and you get a staircase
  that drops to zero on every restart"). Then the mechanism, then the syntax.
  No "In this lesson we will…". *Why:* terse summaries that opened with the
  definition were rewritten across both courses (84 and 80 lessons) because
  learners could pass the checks without understanding why.
- Show the idea with a minimal snippet **taken from the target system**: same
  names, same config keys. Never `foo`/`bar` or a made-up service.
- A small ASCII diagram where the idea has shape (a timeline, a topology, a
  queue), at most 62 columns wide so it fits a phone and a split pane.
- Explain every term once: a word that appears only in a table row or a
  snippet ("span kind") gets a sentence saying what it is for.
- `## Common traps` for the two or three mistakes the checks name, when there are any.
- A `## Try it` section says exactly what to change; `### What to look for`
  says what a correct result looks like (shape and rough size), not the answer.
- **Teach the mechanism, not the outcome.** Before an experiment or quiz, the
  prose explains what governs the result (`net_ticktime`, credit flow); it
  never states what will happen or which option is right.
- At most one callout (`> [!NOTE]`, `> [!TIP]`, `> [!WARNING]`), only when it adds something.
- Short paragraphs, concrete numbers, sentence-case headings, no emoji.
- Numbers in prose are measured on this lab (and say so when hardware matters).
- Tables are good for comparisons (option, meaning, when to use). A table must
  not answer a question the lesson asks.
- Titles and headings name the idea, not the answer ("Why payments is slow"
  gives away the incident).

## Starter and solution rules

- The starter runs without crashing and fails at least one check with a useful message.
- The starter marks the work with `TODO` comments, not blanks that break parsing.
- The solution is idiomatic, minimal, and passes every check.
- Both are complete: nothing depends on another lesson.
- Use a private seeded RNG (`random.Random(7)`) for simulated data. Global RNG
  state is shared with libraries (e.g. id generators) and makes outcomes flaky.

## Questions

Questions always live under `quiz: {questions: [...]}`, for quiz, incident and
experiment lessons alike.

```yaml
quiz:
  questions:
    - id: start
      kind: time                 # omit kind for multiple choice
      prompt: When did the problem start?
      tolerance_s: 120
      hint: Where does the line first leave its usual band?
    - id: cause
      prompt: Which service is the root cause?
      options: [{id: a, label: storefront}, {id: b, label: checkout}]
      answer: b
      multiple: false
      explanation: Checkout retries every failed payment, tripling payments traffic.
    - id: evidence
      kind: query
      prompt: Write a query that shows it.
      language: metricsql
      must_include: [rate]
      expect: {top: {service_name: payments}}
```

Set `kind:` only for `time`, `outcome` and `query`. Without `kind`, a question
with `options` is multiple choice, and one with `input: text` (and no
options) takes a typed answer. An experiment question with numeric bands uses
`options: [{id, label, min, max}]`; bands must meet edge to edge (no gap a
measured value can fall into, no overlap), with every measured value well
inside one band ([verification](verification.md#thresholds-and-bands)).

| Question | Graded against |
|---|---|
| `options` (single or `multiple: true`) | the answer key |
| `input: text` | the answer key, normalised: case, quotes and backticks ignored; numbers in any form (`503`, `HTTP 503`, `four`, `.4`, `0.40`, `40%`); plus an optional `accept: [...]` list of other correct spellings |
| `time` | the real start of the fault, within `tolerance_s` |
| `outcome` | what the experiment actually did: `held`, `rejected` or `aborted` |
| `query` | live data: `must_include`, and `expect: {top: {label: value}}` or `expect: {value: {gt: n}}` |

Explanations teach the *why*; for incidents, also what to do about it on call.
Wrong-answer hints point somewhere to look; they never reveal the answer.

### Question rules

Each rule is a defect an audit found in a shipped course.

- **Quote `yes`, `no`, `on`, `off`, `true`, `false` as option ids and answers.**
  *Why:* YAML 1.1 reads them as booleans; the browser sent `false`, the key
  said `no`, and two questions could not be answered. `lint_lessons.py` flags it.
- **Distractors a knowledgeable person might pick.** The right option is not
  the only plausible one, not the longest or most hedged, not the only one
  with a backticked name. Write options of similar length and form.
- **The answer is nowhere else on the page:** not in the prompt, the title,
  the prose, a table, a hint, the success text of an earlier goal, or the
  scenario drawer (which hides the faulty component until the lesson is done).
- **No 50/50s.** Two options, one obviously wrong, teaches nothing; use 3–5.
- **Facts are checked against the running system,** not memory or the docs:
  latencies, call graphs, which service logs what. Re-check after any
  scenario change.
- **Explanations hold for every outcome the lab can produce.** If the result
  depends on hardware (four queues vs one on a CPU-bound host), say so.
  *Why:* "four queues are faster" contradicted the 0.97× a learner measured on
  a 4-core machine.
- **Experiment outcomes come from a measured run,** not from belief. *Why:* a
  partition experiment documented as "held" was measured "rejected":
  publisher confirms stall until `net_ticktime` gives up on the lost node.
