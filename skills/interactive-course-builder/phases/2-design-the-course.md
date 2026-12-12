# Phase 2: Design the course

**Goal:** turn the concept map into a course structure where any lesson can be
skipped, the whole thing builds to realistic incidents, and each kind of
learner has a recommended path through it.

**Read:** `docs/concept-map.md`, plus [lesson format](../references/lesson-format.md)
and [`examples/rabbitmq-paths.yaml`](../examples/rabbitmq-paths.yaml).

**Produce:** `docs/outline.md` from [`templates/outline.md`](../templates/outline.md),
`paths.yaml` from [`templates/paths.yaml`](../templates/paths.yaml), and a
`course.yaml` with `status: planned` (so the course appears in the catalog with
its outline while lessons are written).

## Checklist

1. [ ] **Group concepts into tracks.** A track is something a person would sign
   up for: "Foundations", "Operating it in production", "Querying it",
   "Investigating incidents". 3–7 tracks. A track may require an optional
   component (for example one backend), and must say so. **A track becomes a
   lesson pack, so its id must be unique across every course on the site**
   (`ls courses/*/lessons`; `incidents` and `operations` are taken).
2. [ ] **Split tracks into modules.** A module is one topic, taught in 2–7 lessons,
   that an experienced person could skip as a whole. Each module lists what it
   **assumes**, in plain words ("Python logging", "SQL joins").
3. [ ] **Write lessons as standalone units.** For every lesson record:
   - id (`track-id/lesson-slug`), title, one-line summary, minutes (3–15)
   - kind: `code`, `config`, `query`, `quiz`, `task`, `experiment` or `incident`
     (code and config need an engine that runs them; `static` cannot)
   - concepts taught (ids from the concept map)
   - **assumes**: concepts the learner should already know, so they can decide to skip
   - **sources**: the real artifacts this lesson is built on
   - what the learner produces, and what the checks will observe
4. [ ] **Order each track by progression,** and record each lesson's stage in
   the outline's `Stage` column (`happy`, `options`, `failure`, `judgment`, `capstone`):
   1. **Happy path:** use it correctly, see it work.
   2. **Shape and options:** the settings and variations people actually use.
   3. **Failure modes:** each high-blast-radius concept gets a lesson where
      something breaks and the learner fixes or diagnoses it.
   4. **Judgment:** when to use it, when *not* to, and what it costs.
   5. **Capstone incidents:** realistic incidents investigated with the system's
      own signals (see below).
5. [ ] **Design the capstone incidents.** 4–8 per course. Each has:
   - a **symptom brief** written the way people really report problems
     ("checkout spins, but not for everyone"). It names no component the
     learner is asked to find; when a change is a suspect, list several (three
     deploys, not the one that broke it)
   - a **hidden fault** from the concept map's failure modes
   - the **fault** ids that cause it (`Fault` column), spelled exactly as the
     adapter's fault catalogue will spell them; phase 3 defines each one
   - the **signals** that reveal it, which must be the target system's own
     (for a library: its API surface, observed through the scenario)
   - graded answers: **when** it started, **where** the cause is, **what** the
     mechanism is, and **evidence**: a query, command or check against the
     scenario, in whatever form the adapter can observe
   - one deliberately misleading symptom (the cause is not where it hurts)
6. [ ] **Check coverage.** Every concept with priority ≥ 9 is taught in at least
   one lesson. Every concept with blast ≥ 3 is taught by a `failure` or
   `capstone` lesson. Everything else is taught or listed in the concept map's
   deliberate gaps. Run `python <skill>/tools/coverage.py courses/<course>`.
7. [ ] **Check skippability.** For each lesson ask: could someone open it
   directly, with nothing done before? If not, fold the dependency into its starter.
8. [ ] **Write the paths.** `paths.yaml`, 3–6 paths, usually: newcomer
   developer, experienced developer, operator, incident fast track, full
   course. For each:
   - **audience** in one sentence ("You run clusters on VMs and get paged"),
     **prerequisites**, a **level**, a 2–4 sentence **summary**
   - **outcomes**: 2–7 things they can do afterwards, each something a lesson
     grades
   - **steps** drawn from the outline: whole tracks, `modules`, `lessons`,
     `skip`, and `optional` for side reading; a `note` says why a step is there
   - hours are never written: `lint_artifacts.py` prints them from the
     outline's minutes, Benchtop computes them from the lessons. Check each
     against the audience's patience (a fast track over 4 h isn't one)

   *Why:* a 13-hour course with one entry point loses everyone who needed
   only a quarter of it; paths make skippability usable.
9. [ ] **Write `course.yaml`** from [`templates/course.yaml`](../templates/course.yaml) with `status: planned` and `outline:` (one
   `{id, title, summary}` per track), plus id, title, tagline, description,
   engine, order, icon, color, level and topics. Phase 4 adds backends and
   scenario defaults; phase 6 sets `status: live`.

## Exit criteria

- `python <skill>/tools/lint_artifacts.py courses/<course>` passes: outline,
  `paths.yaml` (every step resolves, hours printed) and `course.yaml`.
- `python <skill>/tools/coverage.py courses/<course>` passes.
- `cd server && BENCHTOP_COURSES_DIR=../courses python3 -m benchtop validate` passes.
- Every lesson has kind, stage, assumes, sources and a "checks observe" line.
- Every track has a `happy` lesson and a `failure` or `capstone` lesson; at
  least 4 incidents, each naming its fault ids. (The tools check all of this.)

## Common mistakes

- Lessons that only explain. Every lesson makes the learner *do* something that can be graded.
- A capstone that is a quiz about the docs. Incidents need a live system and real signals.
- One giant "advanced" module. If it can't be skipped as a unit, split it.
- A track id another course already uses: two lessons get the same id and one disappears.
- Paths that are the full course minus one pack, or outcomes nobody can test
  ("understand RabbitMQ").
