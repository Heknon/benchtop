# Phase 4: Build the platform

**Goal:** the course runs on Benchtop: its engine runs learner work in a
sandbox and grades it, its backends answer queries, its scenario breaks on
demand and heals itself, on Docker Compose and on the OpenShift chart, for
many users at once. Everything `adapter.md` describes.

**Read:** `docs/adapter.md`, `docs/environment.md`, [platform](../references/platform.md),
[UI rules](../references/ui-rules.md), [team mode](../references/team-mode.md),
[air-gapped operation](../references/air-gapped.md).

**Produce:** the engine (or `static`), backends and scenario; `course.yaml`
backends and scenario defaults; and `docs/platform.md` from
[`templates/platform.md`](../templates/platform.md) (how to run it, where
content lives, which check types and lesson kinds exist, how it runs
multi-user and on OpenShift).

## Checklist

1. [ ] **Reuse first.** Benchtop already has the catalog, paths, accounts,
   progress, runner, drills, query workbench and UI. Write only what the
   subject needs: an engine in `server/benchtop/engines/<engine>/` (or
   `static`), backends in `backends/<id>/`, a scenario in `scenarios/<id>/`,
   check types in the engine's `checks.py`. Record the decision in `platform.md`.
2. [ ] **Content as folders.** Lessons, backends and scenarios live in the
   course folder and are loaded at start-up (`BENCHTOP_RELOAD=1` re-reads
   lessons while writing). Adding a lesson never requires changing platform code.
3. [ ] **Runner / sandbox.** Executes learner work exactly as the adapter
   describes. It runs in a separate process or container: any UID (no fixed
   user), read-only filesystem except a scratch dir, dropped capabilities,
   CPU, memory, process and time limits, and network restricted to what lessons
   need. It holds no secrets and no cluster access. It streams output live.
4. [ ] **Per-user isolation.** Each run gets its own unit on the shared system
   (a vhost and user, a schema, a namespace, a key prefix), created before the
   run and removed after a grace period; a reaper removes idle and orphaned
   ones. Learner credentials reach only that unit.
5. [ ] **Observation.** Implement each observable from `adapter.md`, with run
   attribution. Show what was observed to the learner (an inspector panel), not
   just pass/fail.
6. [ ] **Check engine.** Evaluates a lesson's checks against observations,
   repeatedly while results arrive (pending → pass/fail), with explanatory
   failure messages. Answers, reference solutions, the real fault start and
   the faulty component never reach the browser.
7. [ ] **Controller.** Every operation that touches infrastructure (nodes,
   networks, broker settings, sandboxes, load generators) goes through one
   controller service with a fixed operation list, argv only (never a shell),
   and two drivers: Docker (Compose) and Kubernetes (StatefulSets, pod labels
   selected by NetworkPolicies, owner references for cleanup). Model:
   `server/benchtop/engines/rabbitmq/controller.py`, `controller_docker.py`,
   `controller_k8s.py`.
8. [ ] **Scenario and reset.** Follow [platform: scenario reset](../references/platform.md#scenario-reset):
   reset reaches every service, waits for the whole system, checks every
   response, re-creates topology, restores placement, and returns non-zero if
   any step failed. Faults from lessons expire after `BENCHTOP_FAULT_TTL`.
9. [ ] **Faults, experiments and incidents.** The drills engine applies faults
   at offsets (an offset may be a `{min, max}` range drawn per run), samples a
   steady-state signal, aborts at a limit, always cleans up (also on crash and
   on expiry), and allows one shared activity per course at a time.
10. [ ] **UI.** Course pages come from the shared web app; add only what the
    subject needs (an inspector tab, a console, a map). Per-course strings
    (editor placeholders, example queries, hero text) come from the course,
    never from another course's defaults. Follow [UI rules](../references/ui-rules.md)
    from the first screen, not as a later fix.
11. [ ] **Packaging.** Compose for one machine: one command starts the site and
    the course's services; optional heavy components are opt-in. The Helm
    chart (`deploy/helm/benchtop`) for OpenShift: the course's services as
    templates, no `runAsUser`, group-0 writable data dirs, a Route for each UI a
    learner opens, NetworkPolicies (deny by default, allow what the adapter
    lists), images from `global.imageRegistry`. Pin every version.
12. [ ] **Air-gapped build.** Build only from what `environment.md` lists:
    installed packages, a reachable registry or mirror (public or internal),
    a local cache, loaded images, all pinned. Nothing fetched at runtime:
    fonts, scripts, editor language packs, plugins and images are all local or
    from the deployment's internal registry
    ([air-gapped operation](../references/air-gapped.md)). If a dependency is
    in no listed source, pick an available alternative and record it in
    `platform.md`.
13. [ ] **Smoke test.** Write one trivial lesson end to end (starter fails,
    solution passes) before writing the rest, signed in as two users at once.

## Exit criteria

- One command starts the site with the course; the smoke lesson fails with its
  starter and passes with its solution, for two users concurrently, neither
  seeing the other's run.
- `cd server && BENCHTOP_COURSES_DIR=../courses python3 -m benchtop validate` passes.
- `python <skill>/tools/lint_artifacts.py courses/<course>/docs/platform.md` passes:
  start command, content folders, lesson kinds, check types, runner isolation,
  and the multi-user and deployment table.
- A reset run twice in a row, and once right after a node or service is
  stopped, ends healthy and reports success; a forced failure reports failure.

## Common mistakes

- Executing learner code inside the API process.
- A UI that hides observations, so learners see only a red cross.
- Fetching fonts or libraries from a CDN.
- A reset that fires requests and ignores the answers: queues stay deleted and
  the next drill measures nonsense (it happened; see platform.md).
- `runAsUser: 1000` or a root-owned data dir: OpenShift assigns a random UID
  and the pod cannot write.
- Leftover strings from the course you copied (an OpenTelemetry metric as the
  RabbitMQ query placeholder).
