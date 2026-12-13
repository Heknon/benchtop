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
| Mistakes | `python3 courses/kafka/scripts/test_mistakes.py` | 66/68 mistakes fail with a message naming them; 4/4 alternatives pass. The 2 that pass are listed under Not verified. |
| Quiz facts | checked by the authors against the lab while writing (notes per question below) | every number in a question or explanation was measured on this lab; see "Measured facts" |
| Incidents | `python3 courses/kafka/scripts/test_incidents.py` | 7/7 PASS after the fixes listed under Failures found and fixed (first run 3/7: one harness gap and three lab defects). Details under Incidents. |
| Experiments | `python3 courses/kafka/scripts/test_experiments.py` | 12/12 PASS after two fixes to cooperative-rebalancing: 3 full passes, the same outcome and the same band for every value in every run; cooperative-rebalancing then passed 4/4 more runs. Details under Experiments. |
| Multi-user | `BENCHTOP_AUTH=accounts python3 courses/kafka/scripts/test_multiuser.py` | 12/12 PASS: two learners' runs at once (one graded pass, one fail), separate Kafka users and topic prefixes, 404 across users, each cluster view holds only its own topics; a drawer change by one is attributed to them for the other; one's experiment blocks the other's start (409, named) and stop (403). The message said "A experiment"; fixed to "An experiment". |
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
| kafka-basics/first-records | code | PASS (4.0 s) | fails: `greetings` holds the twenty records (+1) |  |
| kafka-basics/two-groups-one-log | code | PASS (9.0 s) | fails: shipping printed each of the 30 orders once (+1) |  |
| kafka-basics/keys-and-partitions | code | PASS (7.0 s) | fails: Every event has a key (+3) |  |
| kafka-basics/offsets | code | PASS (2.0 s) | fails: You printed each partition's log start (+2) |  |
| kafka-basics/where-ordering-ends | quiz | PASS (- s) | n/a |  |
| kafka-basics/create-topics-in-code | code | PASS (3.0 s) | fails: `invoices` has 6 partitions, each with 3 replicas (+2) |  |
| kafka-basics/accidental-topics | code | PASS (2.0 s) | fails: The run creates no topic (+1) | solution output tail: user run-2ca5d48f65 ready; topics: orders-created / $ python main.py / cannot start: KafkaError{co |
| kafka-basics/retention | experiment | PASS (- s) | n/a |  |
| kafka-basics/adding-partitions | experiment | PASS (- s) | n/a |  |
| kafka-basics/choosing-partition-count | quiz | PASS (- s) | n/a |  |
| kafka-basics/acks-and-isr | code | PASS (2.0 s) | fails: `payments` keeps 3 copies of each partition (+1) |  |
| kafka-basics/broker-loss | experiment | PASS (- s) | n/a |  |
| kafka-basics/durability-settings | quiz | PASS (- s) | n/a |  |
| kafka-basics/cli-debugging | task | PASS (7.0 s) | fails: You printed `tracker`'s lag on each partition (+1) |  |
| kafka-producing/delivery-reports | code | PASS (2.0 s) | fails: Your counts match what the broker stored and refused (+1) |  |
| kafka-producing/lost-on-exit | code | PASS (2.0 s) | fails: All 1000 price changes are on `price-changes` |  |
| kafka-producing/queue-full | code | PASS (2.0 s) | fails: Every click from 0 to 19999 is on `clicks` (+1) |  |
| kafka-producing/delivery-timeout | code | PASS (16.0 s) | fails: Every event from 0 to 29 ends up on `events` (+1) |  |
| kafka-producing/linger-and-batching | experiment | PASS (- s) | n/a |  |
| kafka-producing/compression | code | PASS (5.4 s) | fails: The producer sends under 260 KB for the 5000 snapshots |  |
| kafka-producing/large-messages | code | PASS (3.1 s) | fails: Every document has an event on `documents` (+3) |  |
| kafka-producing/idempotent-producer | code | PASS (9.0 s) | fails: Each payment is on `payments` once |  |
| kafka-producing/retries-that-reorder | experiment | PASS (- s) | n/a |  |
| kafka-producing/partitioner-mismatch | code | PASS (3.0 s) | fails: Each key is on the partition the Java client would choose (+1) |  |
| kafka-producing/headers | code | PASS (4.0 s) | fails: Every record carries the three headers (+2) |  |
| kafka-producing/event-time | code | PASS (2.0 s) | fails: Each record's timestamp is its reading's time (+1) |  |
| kafka-producing/producer-review | quiz | PASS (- s) | n/a |  |
| kafka-consuming/poll-loop | code | PASS (10.0 s) | fails: Every order on `orders` was processed once (+2) |  |
| kafka-consuming/scaling-a-group | experiment | PASS (- s) | n/a |  |
| kafka-consuming/commit-after-processing | code | PASS (28.1 s) | fails: Every order on `orders` reached the sink, across the crash |  |
| kafka-consuming/where-a-group-starts | code | PASS (18.1 s) | fails: Every order on `orders` got a confirmation, including the 60 written before the group existed |  |
| kafka-consuming/out-of-range | quiz | PASS (- s) | n/a |  |
| kafka-consuming/slow-processing | code | PASS (28.1 s) | fails: The consumer never exceeded the maximum poll interval (+1) |  |
| kafka-consuming/commit-on-revoke | code | PASS (19.1 s) | fails: No order was processed twice across the rebalance (+1) |  |
| kafka-consuming/cooperative-rebalancing | experiment | PASS (- s) | n/a |  |
| kafka-consuming/new-group-protocol | code | PASS (22.1 s) | fails: `payments` is a group of the `consumer` type |  |
| kafka-consuming/static-membership | code | PASS (47.2 s) | fails: Restarting `payments-1` did not change the group's assignment |  |
| kafka-consuming/reading-lag | code | PASS (2.0 s) | fails: The lag you printed matches the cluster, partition by partition |  |
| kafka-consuming/replay-from-time | code | PASS (8.0 s) | fails: No order written before 00:02:30 was reprocessed (+1) |  |
| kafka-consuming/resetting-a-group | task | PASS (30.1 s) | fails: `payments` is committed at the first order of 00:02:30 on every partition (+1) |  |
| kafka-consuming/parallel-processing | code | PASS (41.1 s) | fails: Every event reached the sink, across the crash (+2) |  |
| kafka-consuming/poison-pill | code | PASS (49.1 s) | fails: The three unreadable records are in `orders-dlt`, each with an `error` header |  |
| kafka-consuming/retry-topics | code | PASS (20.1 s) | fails: All 57 chargeable orders were charged, each once (+1) |  |
| kafka-consuming/share-groups | code | PASS (16.0 s) | fails: The 6 cold-store jobs were released and redelivered up to the limit of 3 (+1) |  |
| kafka-consuming/choosing-a-pattern | quiz | PASS (- s) | n/a |  |
| kafka-eos/idempotent-sink | code | PASS (20.1 s) | fails: Each of the 550 payments was applied exactly once |  |
| kafka-eos/offsets-with-results | code | PASS (19.1 s) | fails: Each of the 400 orders has exactly one row (+1) |  |
| kafka-eos/which-guarantee | quiz | PASS (- s) | n/a |  |
| kafka-eos/transactional-producer | code | PASS (10.0 s) | fails: A read_committed reader sees exactly the 35 valid orders (+2) |  |
| kafka-eos/read-committed | code | PASS (7.0 s) | fails: None of the 10 aborted payments reached the ledger (+2) |  |
| kafka-eos/consume-transform-produce | code | PASS (19.1 s) | fails: Under read_committed, invoices match orders one-to-one (+1) |  |
| kafka-eos/zombie-fencing | code | PASS (23.1 s) | fails: Under read_committed, invoices match orders one-to-one (+1) |  |
| kafka-eos/hanging-transactions | task | PASS (10.0 s) | fails: No open transaction holds back `orders` any more (+2) |  |
| kafka-eos/dual-writes | experiment | PASS (- s) | n/a |  |
| kafka-eos/transactional-outbox | code | PASS (9.0 s) | fails: `order-events` holds one event per committed order: 35 (+2) |  |
| kafka-eos/when-exactly-once | quiz | PASS (- s) | n/a |  |
| kafka-data/bytes-on-the-wire | code | PASS (4.0 s) | fails: Every key is the order id as UTF-8 text (+2) |  |
| kafka-data/avro-with-registry | code | PASS (3.0 s) | fails: The registry holds the schema under `orders-value` (+1) |  |
| kafka-data/reading-registry-records | code | PASS (8.0 s) | fails: Every order on the topic was decoded and stored once (+2) |  |
| kafka-data/evolving-a-schema | code | PASS (8.0 s) | fails: `orders-value` has a version 2 with `currency` (+2) |  |
| kafka-data/compatibility-modes | quiz | PASS (- s) | n/a |  |
| kafka-data/compacted-topics | code | PASS (11.0 s) | fails: `order-status` is a compacted topic (+1) |  |
| kafka-data/tombstones | code | PASS (7.0 s) | fails: The cache holds exactly the customers that still exist (+2) |  |
| kafka-data/entity-order | code | PASS (4.0 s) | fails: Events are keyed by the order they belong to |  |
| kafka-data/designing-events | quiz | PASS (- s) | n/a |  |
| kafka-data/first-connector | config | PASS (12.0 s) | fails: `legacy-import` and its task are RUNNING (+3) |  |
| kafka-data/converters | config | PASS (11.0 s) | fails: `to-warehouse` and its task are RUNNING (+1) |  |
| kafka-data/transforms | config | PASS (12.0 s) | fails: Each record is keyed by its order id, as plain text (+1) |  |
| kafka-data/connect-errors | config | PASS (12.0 s) | fails: `to-warehouse` and its task keep RUNNING (+3) |  |
| kafka-data/cdc-or-outbox | quiz | PASS (- s) | n/a |  |
| kafka-streams/first-topology | code | PASS (21.1 s) | fails: `paid-orders` holds exactly the paid orders (+1) |  |
| kafka-streams/topology-test-driver | code | PASS (7.0 s) | fails: Your tests pass on your topology (+2) |  |
| kafka-streams/serdes | code | PASS (22.1 s) | fails: The app reaches RUNNING and does not fail (+3) |  |
| kafka-streams/application-id | quiz | PASS (- s) | n/a |  |
| kafka-streams/aggregations | code | PASS (21.1 s) | fails: acme's revenue reaches 7340 cents (+2) |  |
| kafka-streams/record-cache | experiment | PASS (- s) | n/a |  |
| kafka-streams/repartitioning | code | PASS (21.1 s) | fails: `tenant-revenue` is keyed by tenant, not by order (+3) |  |
| kafka-streams/joins | code | PASS (22.1 s) | fails: Orders from gold customers carry `tier` gold (+1) |  |
| kafka-streams/joins-that-miss | code | PASS (22.0 s) | fails: Every order reaches `enriched-orders` exactly once (+2) |  |
| kafka-streams/windows | code | PASS (21.1 s) | fails: acme has 8 orders in the minute from 00:00 (+4) |  |
| kafka-streams/event-time | code | PASS (22.1 s) | fails: acme has 8 orders in the minute from 00:00 (+4) |  |
| kafka-streams/late-records | code | PASS (24.1 s) | fails: The minute from 00:00 is billed once, with the late order (+1) |  |
| kafka-streams/session-windows | code | PASS (21.0 s) | fails: u-1's first session: 3 clicks from 00:00:00 to 00:00:20 (+2) |  |
| kafka-streams/bad-records | code | PASS (22.1 s) | fails: The app is still RUNNING at the end (+2) |  |
| kafka-streams/exactly-once | code | PASS (51.1 s) | fails: No committed count on `click-counts` goes past 200 (+1) |  |
| kafka-streams/restoring-state | experiment | PASS (- s) | n/a |  |
| kafka-streams/interactive-queries | code | PASS (6.0 s) | fails: The app reports 18 orders for acme (+3) |  |
| kafka-streams/streams-or-consumer | quiz | PASS (- s) | n/a |  |
| kafka-production/connecting-securely | code | PASS (3.0 s) | fails: The client talked to the TLS listener |  |
| kafka-production/hanging-connections | code | PASS (2.0 s) | fails: The client is on the TLS listener (+2) |  |
| kafka-production/authorization-errors | task | PASS (9.0 s) | fails: The script listed this user's ACLs (+4) |  |
| kafka-production/client-statistics | code | PASS (7.0 s) | fails: The lab received the producer's statistics, with all 20,000 orders sent (+4) |  |
| kafka-production/measuring-clients | experiment | PASS (- s) | n/a |  |
| kafka-production/hot-partitions | task | PASS (33.1 s) | fails: The script names the hot partition and its key (+2) |  |
| kafka-production/throttled | experiment | PASS (- s) | n/a |  |
| kafka-production/mock-cluster | code | PASS (43.1 s) | fails: At least three tests, all passing on the real code (+1) |  |
| kafka-production/asyncio | code | PASS (5.0 s) | fails: The event loop never stalls for more than 25 ms |  |
| kafka-production/after-a-failover | quiz | PASS (- s) | n/a |  |
| kafka-production/readiness-review | quiz | PASS (- s) | n/a |  |
| kafka-incidents/frozen-dashboard | incident | PASS (- s) | n/a |  |
| kafka-incidents/double-charges | incident | PASS (- s) | n/a |  |
| kafka-incidents/one-tenant-behind | incident | PASS (- s) | n/a |  |
| kafka-incidents/missing-orders | incident | PASS (- s) | n/a |  |
| kafka-incidents/stuck-partition | incident | PASS (- s) | n/a |  |
| kafka-incidents/partner-orders-stuck | incident | PASS (- s) | n/a |  |
| kafka-incidents/silent-sink | incident | PASS (- s) | n/a |  |

`kafka-basics/accidental-topics`: the solution exits non-zero on purpose (it refuses to start
when its topic is missing: the lesson's point), so the suite prints its output tail; all checks pass.

## Mistakes

`scripts/mistakes/` holds 68 realistic wrong answers and 4 equally valid
alternatives (listed in `alternatives.txt`), named `<pack>__<lesson>__<mistake>`, each with a
first-line comment saying what it gets wrong. Each mistake must fail, and the first failing check
must name its mistake; each alternative must pass.

Full run after the last lesson change: `72 case(s), 2 unexpected`.

- **Alternatives that pass:**
  - gzip instead of zstd (180 KB on the wire, inside the budget);
  - a GlobalKTable join (needs no co-partitioning);
  - librdkafka's default isolation level, which is read_committed (Java's is read_uncommitted);
  - AIOProducer without a polling task (its idle timer serves reports, only later).
- **Wrong programs that pass:**
  - an async commit in `on_revoke`;
  - `await producer.flush()` per request in the asyncio lesson.
  Both are traps in their lessons' prose; no check can tell them apart on this lab (see Not verified).
- **Changed during verification:** `kafka-streams/exactly-once` passed an at-least-once program in 2 of 3 runs until the transaction-marker check was added. Rerun: it fails on that check (`log end offsets add up to 600`).
- **Shell scripts:** the 4 `.sh` cases (CLI and ACL lessons) are graded too and fail as intended.

## Experiments

Three full passes of the suite (12 experiments each), then the fixed experiment four more times. Each measured value is listed per run with the band it graded into; every value landed in exactly one band, the same band in every run, and every outcome question accepted exactly one outcome.

| Experiment | Outcome (3 runs) | Measured values (band) |
|---|---|---|
| kafka-basics/retention | rejected, rejected, rejected | skipped: 201, 222, 242 (hundreds) |
| kafka-basics/adding-partitions | rejected, rejected, rejected | moved: 55.5%, 55.5%, 55.5% (half) |
| kafka-basics/broker-loss | rejected, rejected, rejected | stall: 8.09 s, 8.09 s, 10.99 s (long) |
| kafka-producing/linger-and-batching | rejected, rejected, rejected | at-twenty: 21 records, 16.25 records, 21 records (twenty); growth: 50.50×, 54.00×, 50.50× (huge) |
| kafka-producing/retries-that-reorder | rejected, rejected, rejected | plain: 47 records, 46 records, 49 records (few); idempotent: 0 records, 0 records, 0 records (none) |
| kafka-consuming/scaling-a-group | rejected, rejected, rejected | idle: 2, 2, 2 (two) |
| kafka-consuming/cooperative-rebalancing | held, rejected, rejected before the fix; rejected ×4 after | before: eager 6.741 ms, 1339 ms, 1337 ms (none/mid), cooperative ungraded (no samples in its window). After the two fixes below: eager 679, 665, 672.5, 673.4 ms (mid); cooperative 0 ms ×4 (none) |
| kafka-eos/dual-writes | rejected, rejected, rejected | dbfirst: 2, 2, 1 (few); producefirst: 11, 13, 11 (some) |
| kafka-streams/record-cache | rejected, rejected, rejected | cached: 2.5, 2.5, 2.5 (few); uncached: 100, 100, 100 (all) |
| kafka-streams/restoring-state | rejected, rejected, rejected | no-standby: 13.79, 13.83, 13.59 (long); standby: 3.873, 3.816, 3.847 (short) |
| kafka-production/measuring-clients | rejected, rejected, rejected | default: 6.246, 9.899, 8.691 (low); min-bytes: 400.1, 508.1, 497.2 (very-high); short-wait: 50.11, 52.5, 52.51 (mid) |
| kafka-production/throttled | rejected, rejected, rejected | delivered: 551.9, 541.2, 563.6 (more) |

## Incidents

Each incident: reset, the non-fault timeline, wait until earlier faults leave the query window, then the reference evidence query must FAIL (baseline); apply the fault, wait, and it must PASS; every mistake pattern and known-wrong query must be refused during the fault; the cause and mechanism keys must pass and every other option fail. The `time` questions need a real drill (random fault time) and were checked by hand while writing.

| Incident | Run 1 | Rerun after fixes | Baseline / during / wrong refused |
|---|---|---|---|
| frozen-dashboard | PASS (463 s) | not needed | False / True / 2 of 2 |
| double-charges | PASS (613 s) | not needed | False / True / 2 of 2 |
| one-tenant-behind | PASS (463 s) | PASS (428 s) | False / True / 2 of 2 |
| missing-orders | FAIL: harness had no query for the `notifications-v2` pattern | PASS (426 s) | False / True / 3 of 3 |
| stuck-partition | FAIL: the query already passed before the fault (leftover bulk import) | PASS (429 s) | False / True / 2 of 2 |
| partner-orders-stuck | FAIL: HTTP 500 on a `+Inf` answer | PASS (577 s) | False / True / 2 of 2 |
| silent-sink | FAIL: the query read −78,500 (sink frozen since 18:33, caught up mid-window) | PASS (579 s) | False / True / 2 of 2 |

The rerun covered the five incidents that ran after one-tenant-behind's fault or that hit a fixed defect; frozen-dashboard and double-charges ran before any of the defects could reach them. After the rerun: the bulk import stopped within 25 s of a reset, and the warehouse sink was RUNNING after silent-sink's reset.

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| Scenario reset left checkout untouched: one-tenant-behind's bulk import kept running for its full 15 minutes after a reset, and stuck-partition's unreadable record was never skipped (found as lag in stuck-partition's baseline) | The course did not set `reset_loadgen`, and checkout is the load generator, so `reset_scenario` skipped it | `scenario.reset_loadgen: true` in course.yaml; checkout's reset keeps the load rate |
| Warehouse sink frozen for 5.5 hours (18:33–00:06): silent-sink's evidence query read −78,500 when the sink caught up inside its window | Resetting silent-sink restarted the sink with `errors.tolerance=none`; a sink task commits offsets only every 60 s, so the restarted task re-read the express service's plain JSON and died on every restart | The reset stops the connector, moves its offsets to the end of `shipments` with the Connect offsets API, restores the config and resumes it. Checked: inject, 90 s, reset; the sink stays RUNNING and writes ~4 rows/s |
| An evidence answer that evaluates to `+Inf` returned HTTP 500 (partner-orders-stuck, a ratio over a zero rate) | The VictoriaMetrics adapter called `int()` on every value | Non-finite values stay as VictoriaMetrics' string (`+Inf`, `NaN`). The same code is in the observability, rabbitmq and s3 adapters (not changed here) |
| Incident harness: missing-orders reported "no test query trips the mistake pattern" | The query for the `notifications-v2` pattern was in the harness's WRONG list instead of MISTAKE_QUERIES (it was tested and refused) | Moved; WRONG for missing-orders now holds a different wrong query |
| cooperative-rebalancing: the `cooperative` question had no samples in its window in every run | The trial published each scene's result only after its four members had closed (up to 15 s each), so the second value arrived after the 80 s inject phase ended and the trial's series went stale | Each scene publishes as soon as its window closes, before the members leave; inject lengthened to 100 s and the window moved to 105–128 s |
| cooperative-rebalancing: the eager pause measured 0, 0.67 or 1.33 s, and the outcome came out `held` in 3 of 8 runs | Members assigned at the same instant processed full two-second batches in lockstep, so the pause depended on whether all three noticed the rebalance on the same beat (traced per member with a standalone copy of the scene) | Halfway through the settle time each member pauses once for its index times a third of a batch, as independent consumers are out of step; four runs measured 665 to 679 ms. Prose updated |
| Experiment harness: every lab-trial experiment reported "no samples in baseline/recovery" | A trial's series exists only while the trial runs, so a trial experiment has samples during inject only; the harness required all phases | The harness requires samples only in inject for experiments whose inject or steps start a lab trial (all 12). Not a course defect |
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
