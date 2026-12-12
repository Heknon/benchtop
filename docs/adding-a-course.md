# Adding a course

The [interactive-course-builder skill](../skills/interactive-course-builder/SKILL.md)
walks through building a full course: mapping the subject, the outline and paths, the
platform, the lessons, and end-to-end verification. This page is the short version of
where things go.

## 1. Announce it: a planned course

```yaml
# courses/redis/course.yaml
id: redis
title: Redis
tagline: Caching, data structures and running Redis in production.
status: planned          # planned | beta | live
engine: static
order: 50
icon: database
color: "#dc382d"
outline:
  - {id: redis-basics, title: Data structures, summary: "Strings, hashes, sets, sorted sets, streams."}
```

It appears in the catalog under "Coming next" with its outline. Outline ids become
pack ids later, so they must not clash with other courses' packs (`validate` checks).

## 2. Lessons

```
courses/redis/lessons/<pack>/pack.yaml          title, order, modules: [{id, title, lessons: [slugs]}]
courses/redis/lessons/<pack>/<slug>/lesson.md   front matter (kind, minutes, checks, ...) + prose
```

Kinds every course supports: `read`, `quiz`, `query`, `task` (verified against a live
system), `experiment` and `incident` (with the shared scenario). Kinds that run code
(`code`, `config`, `collector`, console tasks) need an engine that supports them.

## 3. An engine, if learners run code against the system

Reading, quizzes, queries and verifications work with `engine: static`. To run learner
code against a new system, add `server/benchtop/engines/<name>/` with an `Engine`
subclass (`engines/base.py`). It implements `run_kinds`, `start_run`, the run's checks,
`health` and any extra routes. Register it in `engines/__init__.py`, then add its
workbench under `web/src/engines/<name>/`.

Anything that changes infrastructure (stopping nodes, sandboxes) goes through a
controller with a Docker driver and a Kubernetes driver, like the RabbitMQ one, so the
course works both locally and on OpenShift with an arbitrary UID.

## 4. Paths

Write `courses/redis/paths.yaml` (see [paths.md](paths.md)). Include one path per
audience, plus `full`.

## 5. Deploy

- Local: add the course's services to `compose.yaml`.
- OpenShift: add its workloads to `deploy/helm/benchtop` behind a `courses.<id>.enabled`
  value, with NetworkPolicies that let the runner reach only what lessons need.

## 6. Check

```sh
./benchtop validate                    # content, paths, ids
cd server && python -m pytest -q tests
```

Set `status: live` once the lessons pass verification.

## 6. Your own platform: your courses, none of the built-in ones

Benchtop can be a platform for your team's own stack. Keep your courses in their own
folder (or repository), outside `courses/`, and switch the built-in courses off:

| Setting | Meaning |
|---|---|
| `BENCHTOP_COURSES_DIR` | Course folders, separated by `:`. The first is the built-in one: `/app/courses:/app/team-courses`. |
| `BENCHTOP_COURSES_DISABLED` | Course ids never to serve. `builtin` stands for every course in the first folder. |
| `BENCHTOP_COURSES` | An allow-list. Empty serves every course found. Prefer the deny list: an allow-list also hides courses you add later. |

A disabled course's engine never starts, so nothing tries to reach its labs.

- **Check:** `BENCHTOP_COURSES_DIR=courses:../team-courses BENCHTOP_COURSES_DISABLED=builtin ./benchtop validate`
- **Local:** `docker compose -f compose.yaml -f compose.team.yaml up -d benchtop` serves
  `./team-courses` (or `BENCHTOP_TEAM_COURSES`) and starts only the site, the runner and
  Postgres. Add your courses' own services to `compose.team.yaml`.
- **OpenShift:** `courses.builtIn: false` in the Helm chart switches off every built-in
  course and its infrastructure. Your courses come from an image derived from Benchtop's
  (`courses.extra.inImage: true`) or from a volume (`courses.extra.volume`). See
  [the chart's README](../deploy/helm/benchtop/README.md#your-own-courses-only) and
  `deploy/helm/benchtop/ci/team-values.yaml`.
- **Some built-ins only:** keep `builtIn: true` and list the unwanted ids in
  `courses.disabled` (or `BENCHTOP_COURSES_DISABLED=rabbitmq,redis`).

Pack ids must still be unique across every course served, built-in or yours, so prefix
yours with the course id (`payments-basics`).

A course that needs its own engine (learner code against a live system) adds code under
`server/benchtop/engines/` and `web/src/engines/`. That part lives in your copy of the
platform. Content-only courses (`engine: static`) and courses that reuse an existing
engine need no platform changes at all.
