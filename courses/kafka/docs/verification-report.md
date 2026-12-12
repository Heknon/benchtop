# Verification report: Apache Kafka for application developers

## Run

- **Date:** 2026-12-12
- **Commit:** the commit that adds this file (scripts and lessons at that commit)
- **Components enabled:** 3-broker Kafka 4.3.2 (KRaft, SASL/SCRAM, ACLs), Kafka Connect, Apicurio
  registry, VictoriaMetrics, the orders platform (`scenarios/orders`), kafka-controller (local
  driver), Benchtop API with the warm runner pool. Grafana was not running (the health page shows
  it down); no lesson grades through Grafana.
- **Machine:** 4 vCPU, 15 GB RAM, Ubuntu 24.04 (cloud container, no Docker daemon)

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `python3 skills/interactive-course-builder/tools/{lint_artifacts,lint_lessons,check_sources,coverage}.py courses/kafka && (cd server && python3 -m benchtop validate)` | PASS. lint_lessons: 0 errors, 14 warnings (the tenant name `acme` reads as generic; JSON connector starters cannot carry a TODO comment). 589 cited source paths exist. 68/73 concepts taught, 5 deliberate gaps. |
| Lessons | `RESULTS=… python3 courses/kafka/scripts/test_lessons.py` | 106/106 PASS: 72/72 solutions of code, config and task lessons pass every check, and 72/72 starters fail at least one; 15/15 quizzes and the static questions of 12 experiments and 7 incidents accept their keys through the API. |
| Mistakes | `python3 courses/kafka/scripts/test_mistakes.py` | {{MISTAKES}} |
| Quiz facts | checked by the authors against the lab while writing (notes per question below) | every number in a question or explanation was measured on this lab; see "Measured facts" |
| Incidents | `python3 courses/kafka/scripts/test_incidents.py` | {{INCIDENTS}} |
| Experiments | `python3 courses/kafka/scripts/test_experiments.py` | {{EXPERIMENTS}} |
| Multi-user | `BENCHTOP_AUTH=accounts python3 courses/kafka/scripts/test_multiuser.py` | {{MULTIUSER}} |
| Platform tests | `cd server && python3 -m pytest -q` | 126 passed |
| Packaging | `docker compose config -q`; `helm lint deploy/helm/benchtop` (default and `ci/kubernetes-values.yaml`); `helm template` | PASS for config, lint and render (109 objects, the Kafka nodes, Connect, registry, orders and controller included). Image build and start: not verified (no Docker daemon here). |
| Air gap | `unshare -rn` around the static tools | PASS for the static tools. The stack and suites offline: not verified. |
| UI | `node courses/kafka/scripts/ui_states.js`, `node courses/kafka/scripts/races.js`, `screenshots.py` | see [ui-review.md](ui-review.md) |

## Lessons

All 106 lessons, from `test_lessons.py` (the solution's run time in brackets; for quizzes,
experiments and incidents the static questions' keys). "Starter fails" names the first failing
check and how many more fail.

| Lesson | Kind | Solution | Starter | Notes |
|---|---|---|---|---|
{{LESSON_ROWS}}

`kafka-basics/accidental-topics`: the solution exits non-zero on purpose (it refuses to start
when its topic is missing: the lesson's point), so the suite prints its output tail; all checks pass.

## Mistakes

`scripts/mistakes/` holds {{N_MISTAKES}} realistic wrong answers and {{N_ALT}} equally valid
alternatives (listed in `alternatives.txt`), named `<pack>__<lesson>__<mistake>`, each with a
first-line comment saying what it gets wrong. Each mistake must fail, and the first failing check
must name its mistake; each alternative must pass.

{{MISTAKE_DETAIL}}

## Experiments

{{EXPERIMENT_ROWS}}

## Incidents

{{INCIDENT_ROWS}}

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| A restarted broker rejected the admin SCRAM login (17:39–17:58); checks failed with "checker could not read the cluster" | Unknown; the metadata log held the correct 8192-iteration credential | The controller logs in on each restarted broker alone and upserts the credential if that fails (`heal_scram`), in a background thread. Every lesson that ran in that window was rerun. |
| Kafka Connect stopped after logging 1 GB of SCRAM errors | Same broker fault | Log trimmed, Connect restarted; the controller fix prevents the cause |
| Topics deleted by a lesson reappeared ("ghost topics") | The engine's admin asked for metadata by topic name, which auto-creates the topic, and about 30 spawn workers left over from API restarts kept refreshing it | Full metadata requests only; pool workers exit when their parent does. 41 ghosts deleted; none returned in 90 s. Lessons rerun. |
| Runs failed with "Unable to create broker thread" | glibc malloc arenas under the runner's address-space limit | `MALLOC_ARENA_MAX=2` for runs (set with `mallopt` in forked warm children) |
| Topic checks said a config was set when it came from the broker default | `ConfigEntry.source` is an int, compared as a name | Mapped through `ConfigSource`; new `set_on_topic` requires a dynamic topic config |
| A `compare` of two empty topics passed | Two empty sides match | `compare` fails on an empty left side unless `allow_empty` |
| Consumer groups survived scenario resets (`notifications-v2`, `partner-api`), so the next incident started from a wrong baseline | Resets did not delete the groups the faults created; a killed JVM's member lingers about 45 s | Resets delete them, retrying while the group is non-empty (`partner-api` in the background, 45 tries). Incidents rerun. |
| 14 connectors and stray users from finished runs | The sweeper looked only at users | It collects orphaned run ids from users, `run-` topics and connectors; `purge_run` deletes connectors by prefix |
| `kafka-transactions.sh abort` could not be used by learners | Aborting needs cluster rights a run user must not have | A wrapper on the run's PATH sends the abort to the engine, which checks that the topic carries the run's prefix and that every value is numeric, then aborts as admin |
| `console: true` in a lesson crashed the catalog | `public()` expected a dict | Accepts `true` |
| The workbench page went blank as soon as a run started | The run payload carries `cluster: {}` until the snapshot exists; the workbench read `cluster.groups.map` | `useRun` fills in missing lists. Found by `ui_states.js`, which now reports blank screens and page errors. |
| `kafka-production/asyncio`: the mistakes corpus listed "no polling task" as a wrong program that passes | It is not wrong: AIOProducer's idle timer calls `flush(0)` at least every 0.1 s, so reports still arrive, only later | Moved to the alternatives; the lesson's prose now says what serves the reports without a poller |
| `kafka-streams/exactly-once` passed an at-least-once program with `commit.interval.ms=100` in 2 of 3 runs | Whether the crash leaves duplicates depends on its timing | New check: the log end of `click-counts` must exceed its 600 updates (commit markers), which an at-least-once run never does. The offsets check now appends a lesson's `fail` text. Lesson and its mistakes rerun: solution passes, the mistake fails on the new check. |

## Deviations from the outline

Where the lab or the engine could not grade what the outline asked, the lesson grades the closest
behaviour it can and the prose says so. From the authors' notes:

| Lesson | Outline asked | What it grades instead | Why |
|---|---|---|---|
| kafka-basics/broker-loss | acks=1 loses acknowledged records when a leader dies | The delivery stall after the leader is killed (measured 8.95 s and 10.04 s, matching `broker.session.timeout.ms` = 9000) | 5 runs at up to 4000 records/s, one with replication throttled: 0 records lost with acks=1 every time (followers on loopback trail by milliseconds). The question says so. |
| kafka-basics/acks-and-isr | statistics show acks=-1 | acks=0 is caught (delivery offsets are -1); acks=1 vs all is not graded | librdkafka statistics carry no acks field |
| kafka-basics/accidental-topics | the consumer subscription creates the stray topic | the starter's `admin.list_topics(TOPIC)` creates it | Measured: a librdkafka consumer does not auto-create; a named metadata request does |
| kafka-producing/compression | batches use zstd | bytes on the wire (`brokers.*.txbytes` 50–260 KB for 5000 records) | No check reads a batch's codec. Measured: none 1.77 MB, lz4 330 KB, zstd 190 KB, gzip 180 KB, so gzip is a valid alternative |
| kafka-consuming/share-groups | the group check shows a share group | the sink's accept/release/reject counts from both pods | confluent-kafka 2.16.2's admin client does not list share groups |
| kafka-eos/idempotent-sink | upsert by id into SQLite | count + unique on the append-only sink | The engine sink is append-only |
| kafka-eos/zombie-fencing | pod 1 exits non-zero | pod 1's own "fenced … exiting" line plus completeness | The exit check reads only the last program to exit |
| kafka-production/authorization-errors | write the minimal prefixed ACLs | read the errors, list the run's ACLs, fix the names | A run user cannot create ACLs without being able to grant itself other runs' topics |
| kafka-production/client-statistics | printed values agree with the statistics | both match the same expected final values | No check compares output with statistics |
| incidents | evidence by console commands | evidence as MetricsQL queries graded against VictoriaMetrics | Console output is not gradable; the queries show the same facts |

## Not verified

| Item | Why not | How to verify |
|---|---|---|
| Image build and Compose start (default and optional components) | No Docker daemon in this environment | `docker compose build && docker compose up -d`, then `test_lessons.py` against it |
| Helm install under a random UID, smoke lesson through the Route | No cluster here | `helm install` on OpenShift, then `LAB_URL=<route> test_lessons.py kafka-basics/first-records` |
| Lesson and incident suites with the network blocked | The lab runs on this host's loopback; blocking the network around the API would also cut it from the brokers | Start the Compose stack on an internal network and rerun the suites |
| Grafana dashboard `kafka-orders` | Grafana was not running here | Open it with the stack up; no lesson grades through it |
| `kafka-consuming/commit-on-revoke`: an async commit in `on_revoke` passes | With librdkafka the async commit still reaches the coordinator before the rejoin, so the lab cannot produce the duplicates it risks | Documented in the lesson's prose as a trap; no check can tell |
| `kafka-production/asyncio`: `await producer.flush()` per request passes | At the lesson's load the latency stays under the threshold | Documented in the lesson's traps with its measured p99 (124 ms) |
| CI | The repository has no CI configuration | Run the commands above in CI |
