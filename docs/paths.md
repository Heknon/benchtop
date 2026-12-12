# Recommended paths: `paths.yaml`

Each course can have a `paths.yaml` next to its `course.yaml`. It lists paths through
the course for different audiences. It is declarative: a path names packs, modules
and lessons that already exist. It never copies or reorders lesson content.

```yaml
paths:
  - id: app-dev-new                 # lowercase, unique in the course; used in URLs
    title: App developer, new to RabbitMQ
    icon: code                      # activity archive blocks code compass database map rabbit rocket search server ship siren workflow zap
    featured: true                  # also shown on the catalog page
    level: beginner                 # beginner | intermediate | advanced | mixed
    audience: You write services that will publish and consume, and you have not used RabbitMQ before.
    summary: >
      What the path covers, in two or three sentences.
    prerequisites: [Python basics]
    outcomes:
      - Consume with manual acks and a prefetch that fits the work
    steps:
      - pack: amqp                                  # a whole pack, in its own order
      - pack: reliability
        modules: [failures]                         # only these modules
      - pack: scale
        lessons: [confirm-windows, prefetch-and-acks]   # only these lessons (slugs), in this order
        note: The client-side half of throughput.   # shown on the path page
      - pack: observing
        lessons: [message-rates]
        optional: true                              # counted apart from the core hours
      - pack: operations
        skip: [perf-test]                           # the pack minus these lessons
```

A step uses at most one of `modules`, `lessons` and `skip`.

## Hours

A path's hours are the sum of its lessons' `minutes`, rounded **up** to the next half
hour. Optional steps are summed separately and shown as "+ N optional". A lesson
listed twice counts once. Because hours are computed, a path stays true when lessons
are added, removed or re-estimated.

## Validation

Every reference is checked when the course loads: the pack, every module and every
lesson slug, plus the step keys, the level and duplicate path ids. A broken path is
left out of the site, reported in `/api/meta` (`errors`) and shown to admins on the
catalog page. Building the image runs the same check:

```sh
./benchtop validate            # or: PYTHONPATH=server python -m benchtop validate courses [--json]
```

It prints each course and each path with its hours, and exits 1 on any error.

## API

- `GET /api/meta`: `courses[].paths` holds each path's summary (id, title, level, hours, lessons)
- `GET /api/courses/<course>`: the course with its full paths (steps, resolved lesson ids)
- `GET /api/courses/<course>/paths` and `/paths/<path>`
- `PUT /api/progress/path` `{"course": "<course>", "path": "<id>" | null}`: follow a path (kept per user)

## Writing good paths

- One path per real audience, named by the person ("Cluster operator"), not by topic.
- Always include `full`, the whole course in teaching order.
- Keep `audience` to one sentence the reader can recognise themselves in.
- Outcomes are things the learner can do afterwards, checked by the path's own lessons.
- Use `optional` for depth that is useful but not needed for the outcomes.
