---
name: interactive-course-builder
description: Build a complete, auto-graded, skippable interactive course for a codebase or technology as a new course on the Benchtop site, verified end to end. Use when asked to create training, a course, labs, exercises, onboarding or a "crash course" for a system, library, platform or tool.
---

# Interactive course builder

Given access to a codebase or a technology, produce a **complete course** on
**Benchtop**, the one site that serves every course. The course is:

- **in depth**: from the happy path, through failure modes, to realistic incidents
- **skippable**: packs → modules → standalone lessons, each declaring what it assumes
- **guided**: recommended paths per audience (newcomer, experienced, operator,
  incident fast track, full course), each with outcomes and hours
- **auto-graded**: every exercise is checked against real, observable behaviour
- **multi-user**: works for a team on one OpenShift deployment, with per-user
  isolation, as well as for one person on a laptop
- **verified end to end**: every solution passes, every starter and every
  realistic mistake fails, every injected fault produces its evidence, all by script

The work is split into **phase 0 plus seven phases**. Each phase has a checklist and
produces one **required artifact**. The next phase starts by reading that
artifact. **Never start a phase until the previous phase's exit criteria are
met.** If you are unsure, re-read the phase file; don't improvise.

| # | Phase | Read | Produce |
|---|---|---|---|
| 0 | [Check the environment](phases/0-check-the-environment.md) | this machine, `server/benchtop/` | `docs/environment.md` |
| 1 | [Map the subject](phases/1-map-the-subject.md) | the target system, `environment.md` | `docs/concept-map.md` |
| 2 | [Design the course](phases/2-design-the-course.md) | `concept-map.md` | `docs/outline.md`, `paths.yaml`, `course.yaml` (planned) |
| 3 | [Define the subject adapter](phases/3-define-the-adapter.md) | `outline.md` | `docs/adapter.md` |
| 4 | [Build the platform](phases/4-build-the-platform.md) | `adapter.md`, `environment.md` | an engine, backends, a scenario + `docs/platform.md` |
| 5 | [Write the lessons](phases/5-write-the-lessons.md) | `outline.md`, `adapter.md`, `platform.md` | lesson packs |
| 6 | [Verify](phases/6-verify.md) | everything | `docs/verification-report.md` |
| 7 | [Review the UI](phases/7-review-the-ui.md) | the running site | `docs/ui-review.md` + screenshots |

Paths in this skill are relative to the course folder, `courses/<course>/`,
unless they start with `server/`, `web/` or `deploy/` (the Benchtop root). On a
team's own platform the course folder may be `team-courses/<course>/` instead,
served with the built-in courses switched off; see
[platform](references/platform.md#adding-a-course-to-benchtop).
Templates for every artifact are in [`templates/`](templates).

## Benchtop layout

```text
courses/<course>/
  course.yaml          id, title, tagline, description, engine, status, order, icon, color,
                       level, topics, backends.enabled, scenarios, scenario defaults;
                       planned courses carry outline: [{id, title, summary}]
  paths.yaml           recommended paths (templates/paths.yaml)
  lessons/<pack>/      pack.yaml + one folder per lesson; lesson ids are <pack>/<slug>
  backends/<id>/       backend plugins (plugin.yaml, adapter.py)
  scenarios/<id>/      the shared system lessons break (plugin.yaml, app.py)
  deploy/              config the course's services mount (broker config, scrape config)
  scripts/             test_lessons.py, test_incidents.py, test_mistakes.py, mistakes/
  docs/                the phase artifacts and evidence/ (not served)
server/benchtop/       the platform: catalog, accounts, progress, runner, drills
server/benchtop/engines/<engine>/   what one technology needs: checks.py, runs, controller
deploy/helm/benchtop/  the one Helm chart (OpenShift)
```

- **Pack ids are unique across all courses.** Lesson ids are `<pack>/<slug>`
  site-wide, so a second `incidents` pack collides. Prefix with the course
  (`redis-incidents`) when in doubt.
- **Engine:** reuse one (`otel`, `rabbitmq`), add `server/benchtop/engines/<name>/`
  for a technology whose learner code must run against a live system, or use
  `static` when lessons are reading, quizzes, queries and verifications only.
- **Validate** after every content change:
  `cd server && BENCHTOP_COURSES_DIR=../courses python3 -m benchtop validate`
  (non-zero exit on a broken course, pack or paths file). For a team folder,
  `BENCHTOP_COURSES_DIR=../courses:../team-courses`.

## Rules that apply in every phase

1. **Real artifacts only.** Every concept, lesson, check and incident points at
   real files, components, configs, commands, metrics or APIs of the target
   system: a path, a symbol, a config key. Generic "an example service" content is
   a defect. `tools/check_sources.py` enforces this.
2. **Grade behaviour, not text.** A check observes what the learner's work
   *did* (output, state, telemetry, responses, files), not whether their source
   contains a keyword. Keyword checks are allowed only as a secondary hint.
3. **Failures explain themselves, answers stay hidden.** Every failing check
   says what it saw and how far off it was, never what to type. Nothing the
   learner is asked to find (the faulty service, the fault start, the answer
   key) reaches the browser before they answer.
4. **Skippable by construction.** No lesson depends on work done in another
   lesson. Every lesson ships complete starter material.
5. **Prove it, don't claim it.** Nothing is "done" until a script demonstrates
   it, and numbers in lessons (thresholds, bands, "about 240 ms") come from
   measurement, not belief. Write down anything you could not verify, and why.
6. **Use the sources phase 0 found, and nothing else.** Phase 0 records what is
   reachable from this machine: the public internet (web search, vendor docs,
   issue trackers, public registries) or, on an air-gapped network, the
   organisation's own resources (Sourcegraph, an internal docs site or wiki,
   internal Git, an artifact repository such as Artifactory or Nexus, an
   internal image registry, MCP connectors in the session). Research with any
   of them; install only from a registry it lists, pinned. Two things stay
   fixed whatever is reachable: every claim a lesson makes is confirmed against
   the installed target (a web page or wiki is a lead, not proof), and the
   finished course runs with no public internet, pulling only from the
   deployment's internal registry. See [air-gapped operation](references/air-gapped.md).
7. **Built for a shared deployment.** Every course runs multi-user on one
   OpenShift install: per-user isolation, a shared scenario whose faults
   expire, arbitrary UIDs, Routes and NetworkPolicies, LDAP or local accounts.
   See [platform](references/platform.md).
8. **Stop and ask** only when the subject itself is ambiguous: two systems with
   the same name, or no access to the code. Otherwise decide, write the
   decision in the artifact, and keep going.

## References

| Reference | Use it in phase |
|---|---|
| [Lesson format](references/lesson-format.md) | 2, 5 |
| [Check patterns](references/check-patterns.md) | 3, 5 |
| [Subject adapter template](references/adapter-template.md) | 3, 4 |
| [Platform](references/platform.md) | 0, 3, 4 |
| [Verification](references/verification.md) | 6 |
| [UI rules and AI-slop anti-patterns](references/ui-rules.md) | 4, 7 |
| [Multi-user and team mode](references/team-mode.md) | 3, 4 |
| [Air-gapped operation](references/air-gapped.md) | 0, 4, 6 |

## Tools

Plain Python 3.9+ scripts using only the standard library (PyYAML is used if
installed; `course.yaml` and `paths.yaml` checks need it). `tools/` means this
skill's `tools/` folder; run them from the Benchtop root, e.g.
`python <skill>/tools/coverage.py courses/<course>`. Each accepts one course
(`courses/<course>`), the `courses/` folder (every course), or explicit files;
the old one-lab-per-repo layout (`course/`, `plugins/lessons/`) still works.
Each prints one line per problem and exits non-zero on any error.

| Command | What it checks |
|---|---|
| `tools/preflight.py --target <target> --course courses/<course> [--online] [--resource name=url ...]` | writes `docs/environment.md`: runtimes, build tools, loaded images, browsers, cluster tools, package sources, and the research sources that answered (the public internet with `--online`, each internal `--resource`); no network use without those flags |
| `tools/lint_artifacts.py courses/<course>` | `course.yaml` (keys, engine, status, planned outline), `paths.yaml` (steps resolve against the outline or packs, audience and outcomes present, hours), each artifact in `docs/` complete with no `{{placeholders}}`; score arithmetic, ≥ 4 incidents, time-boxed faults, spike output, ticked final UI pass; track ids unique across courses |
| `tools/check_sources.py courses/<course> [--repo <target>]` | every cited path exists (default root: the course folder, so extract a product's install into `target/`); `path#Symbol` defines the symbol; `path:N` has N lines |
| `tools/lint_lessons.py courses/<course>` | check types are ones `docs/adapter.md` defines; front matter, `assumes`, `sources`, checks or questions, hints, starter and solution; no slop or emoji; quiz giveaways (answer in the prompt, longest option, `Answer:` hints), YAML-boolean ids, fixed incident fault offsets, one-sided evidence bounds, gapped or overlapping bands, diagrams over 62 columns; pack ids unique site-wide; kinds the engine can run; `paths.yaml` against real lessons, with hours |
| `tools/coverage.py courses/<course>` | every concept with priority ≥ 9 is taught; every blast ≥ 3 concept has a `failure` or `capstone` lesson; the rest are taught or deliberate gaps; outline and lesson folders match (`--allow-missing` while lessons are still being written) |
| `tools/extract_image.py <image> <path> <dest>` | copies a folder out of a container image straight from its registry (Docker Hub, ghcr, an internal mirror), no Docker daemon; builds `target/` for a product |
| `tools/screenshots.py --base <url> --page name=/path ... --course courses/<course>` | screenshots at every width and theme into `docs/screenshots`, and horizontal overflow per page; uses a local Playwright or Chromium, never downloads one |

The tools themselves need no network (only `preflight.py --online/--resource`
makes connections, to test reachability, and `extract_image.py` pulls from the registry you name). `tools/` was verified by running every tool inside
a network namespace with no interfaces (`unshare -rn`).

## Worked examples

- [`examples/signal-lab-ops/`](examples/signal-lab-ops) holds a filled
  `concept-map.md` and `outline.md` for a small course about the observability
  course's shop. `check_sources.py --repo <Benchtop root>`, `lint_artifacts.py`
  and `coverage.py` pass on it. Read it before phase 1 to see the expected depth.
- [`examples/rabbitmq-paths.yaml`](examples/rabbitmq-paths.yaml) is a trimmed
  copy of the RabbitMQ course's paths. Read it before writing `paths.yaml`.
- `courses/rabbitmq/` was built with this skill: its `docs/` folder is a full
  set of phase artifacts, and its verification report lists every defect the
  rules below now prevent.

## Reference implementation

Benchtop itself. Reuse its platform in phase 4: the catalog, paths, accounts
(LDAP or local), progress, the runner, the drills engine (experiments and
incidents), the query workbench and the UI are subject-agnostic. Write an engine,
backends and a scenario for the target instead of rebuilding them.
