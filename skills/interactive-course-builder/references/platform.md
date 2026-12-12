# Platform

Benchtop is the platform: one site, many courses. Everything subject-specific
lives in the course folder and in the course's engine (see
[adapter template](adapter-template.md)).

## Required capabilities

| Capability | Minimum |
|---|---|
| Content loading | courses, packs, modules and lessons from folders; `BENCHTOP_RELOAD` while writing; a broken course reported, not fatal; `python -m benchtop validate` fails CI on it |
| Catalog and paths | every course in `courses/*/course.yaml`; planned courses show their outline; `paths.yaml` per course, hours computed from lesson minutes |
| Runner | separate process or container; any UID; read-only FS plus scratch; CPU, memory, PID and time limits; restricted network; no secrets; live output |
| Per-user isolation | each run gets its own unit on the shared system (vhost and user, schema, namespace, key prefix); removed after a grace period; a reaper for idle and orphaned units and sandboxes |
| Check engine | pattern checks with explanatory details; pending → final; answers, fault start and faulty component never sent to the browser |
| Inspector | shows what was observed (not just pass/fail), with links into the subject's own tools |
| Query workbench | editor with highlighting and completion; table and chart results; time range; per-course placeholder and examples |
| Experiments and incidents | timeline engine, randomised fault start, steady-state sampling, abort limit, guaranteed cleanup, one shared activity per course at a time |
| Controller | the only component that touches infrastructure; fixed operations; Docker and Kubernetes drivers |
| Progress | done / known / todo per lesson; "continue" jumps to the next unfinished lesson; nothing is locked by progress |
| Accounts | open mode (no login), local accounts, LDAP ([team mode](team-mode.md)) |
| Packaging | Compose for one machine; the Helm chart for OpenShift; optional components opt-in; pinned versions |
| Offline | no runtime network fetches ([air-gapped](air-gapped.md)) |

## Adding a course to Benchtop

**Where the course lives.** A built-in course goes in `courses/<course>/`. A team
building a platform for its own stack keeps its courses in a separate folder
(`team-courses/<course>/`, often its own repository), served next to the
built-in ones or instead of them: `BENCHTOP_COURSES_DIR=courses:team-courses`,
`BENCHTOP_COURSES_DISABLED=builtin` (Compose: `compose.team.yaml`; Helm:
`courses.builtIn: false` and `courses.extra`). Every path below is relative to
that course folder either way. See `docs/adding-a-course.md`, section 6.

1. `courses/<course>/course.yaml`: id (the folder name), title, tagline,
   description, `engine: otel | rabbitmq | static | <new>`,
   `status: planned | beta | live`, order, icon, color, level, topics; for
   live courses `backends: {enabled: [...]}` (overridable per deployment with
   `BENCHTOP_<COURSE>_BACKENDS`), `scenarios: [...]` and
   `scenario: {reset_loadgen, default_rps, max_rps}`; for planned courses
   `outline: [{id, title, summary}]`.
2. Lessons in `lessons/<pack>/`, pack ids unique across all courses.
3. `paths.yaml` ([template](../templates/paths.yaml)).
4. Backends in `backends/<id>/` (`plugin.yaml`, `adapter.py`), the scenario in
   `scenarios/<id>/` (`plugin.yaml`, `app.py` with `/_stats`, `/_chaos` and, on
   the load generator, `/_load`), mounted config in `deploy/`.
5. The engine: `static` covers reading, quizzes, queries and Verify-graded
   tasks. A course whose learners run code against a live system adds
   `server/benchtop/engines/<engine>/` (an `Engine` subclass with `run_kinds`,
   a `checks.py`, and its routes) and registers it in `engines/__init__.py`.
   Check types live in the engine's `checks.py`.
6. Settings are `BENCHTOP_*` environment variables (`server/benchtop/config.py`);
   an engine's own are `BENCHTOP_<ENGINE>_*`.
7. Scripts in `scripts/`: `test_lessons.py`, `test_incidents.py`,
   `test_mistakes.py`, `test_experiments.py`.
8. `cd server && BENCHTOP_COURSES_DIR=../courses python3 -m benchtop validate`
   (a team folder: `BENCHTOP_COURSES_DIR=../courses:../team-courses`, plus
   `BENCHTOP_COURSES_DISABLED=builtin` to check it on its own).

## Multi-user and OpenShift

Every course is deployed by one Helm chart (`deploy/helm/benchtop`) to
OpenShift, for a team. Requirements:

| Requirement | Rule | Why |
|---|---|---|
| Per-user isolation | a run gets its own unit (a vhost and user per run on RabbitMQ); credentials handed to learner code reach only that unit | two learners on one broker otherwise read each other's queues and pass each other's checks |
| Shared scenario | one scenario per course; lesson faults expire after `BENCHTOP_FAULT_TTL` (900 s); who set what is shown; `BENCHTOP_SCENARIO_CONTROL` can restrict it to admins | one forgotten fault otherwise breaks the scenario for everyone |
| Arbitrary UID | no `runAsUser` or fixed UID in images or the chart; data dirs owned by group 0 and group-writable (`chgrp -R 0 && chmod -R g=u`); `HOME` set to a writable dir | OpenShift's restricted SCC runs pods as a random UID in group 0 |
| Routes | each UI a learner opens (the site, Grafana, a management console) has a Route and a `*_PUBLIC_URL` setting; deep links use the public URL | links built from in-cluster service names do not resolve in a browser |
| NetworkPolicies | deny by default; allow what the adapter lists (site → runner, runner → the run's unit, controller → nodes); fault isolation by pod label | the runner executes untrusted code; a network fault must cut only what it names |
| Auth | LDAP (`BENCHTOP_LDAP_*`) or local accounts (`BENCHTOP_AUTH`); admins from a group or the bootstrap account | teams sign in with their directory account |
| Secrets | from Kubernetes Secrets, never baked into images or `values.yaml` defaults | the image is shared across deployments |
| Controller RBAC | a ServiceAccount with only the verbs its driver uses, in its own namespace | the controller is the one component that can break the cluster on purpose |

### Controller

Every operation that touches infrastructure (stop, kill, pause or restart a
node; cut a network; change a broker setting; start a load generator; create a
sandbox) goes through the controller service, never through the site or the
runner:

- a fixed operation list, argv only (never a shell), output capped
- one module of operations (`controller.py`) and one driver per platform:
  **Docker** (`controller_docker.py`, Compose, the Docker socket) and
  **Kubernetes** (`controller_k8s.py`: scale StatefulSets, delete pods,
  `SIGSTOP` via exec, label a pod that a deny-all NetworkPolicy selects)
- everything it creates is labelled and owner-referenced, and a reaper removes
  idle (20 min) and orphaned (10 min) sandboxes, with their networks and volumes

*Why:* the RabbitMQ course first drove nodes through the Docker socket only,
which cannot exist on OpenShift; the operations had to be split from the driver.

## Scenario reset

A reset returns the shared system to a known healthy state, and says if it
couldn't. Faults leak from one drill into the next whenever it doesn't.

1. **Reach every service,** including the load generator, which is often a
   fault target too. *Why:* the reset skipped `orders` (role `loadgen`), so its
   routing-key fault leaked into the next incident.
2. **Wait for the whole system** (every node up, every service healthy) before
   re-creating anything, with a deadline. *Why:* re-declaring queues while a
   node was still stopped left `shipping` and `billing` deleted, and an
   experiment flipped between held and rejected.
3. **Check every response,** retry transient errors, fail loudly on the rest.
4. **Re-create the full topology** and restore placement (queue leaders back
   on their home nodes, partitions rebalanced).
5. **Clear state that outlives a fault:** restart a service whose cumulative
   counters or caches keep the fault visible. *Why:* after the cardinality
   incident the shop kept exporting every user-id series until restarted, so
   the next run of the incident started out broken.
6. **Avoid the system's own quirks:** if a version bug makes a state sticky
   (RabbitMQ 3.13.7 queues that recovered transient messages never set
   `redelivered` again), re-create what it affects, record the reproduction in
   `docs/evidence/`, and don't build a check on that signal alone.

## Faults and drills

- Every fault has a time limit: lesson faults the TTL, drill faults the drill's
  end, load generators their own duration; `{"reset": true}` clears everything.
- A fault acts on what is already running (reopen connections if a setting is
  read at open time) and spares the platform's own connections.
- The fault step of an incident has a randomised start (`at: {min, max}`);
  the real start is stored server-side and revealed only by a correct answer.
- Settle before measuring: a rate window still holds the previous drill's
  fault for its full length.
- One unclean stop of the whole system can leave it hung (classic mirrored
  queues whose nodes all died). Document the orderly recovery in the course's
  `docs/platform.md`; it is also worth teaching.

## Building from scratch

When the platform doesn't fit at all, build the same shape:

```text
browser ──▶ site (catalog, lessons, checks, progress, drills)
              │ submit                       │ fault
              ▼                              ▼
           runner (sandbox) ──▶ target ◀── controller (Docker | Kubernetes)
              ▲                    │
              └── check engine ◀───┘ observable state
```

Build the smallest vertical slice first: one lesson of each kind, from
submission to graded result. Then add content.
