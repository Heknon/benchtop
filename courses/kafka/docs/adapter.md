# Subject adapter: Apache Kafka 4.3 for application developers

How learners work with the lab's Kafka cluster, what the checks read, and which faults
the lab can inject. The engine is `server/benchtop/engines/kafka/`; the shared scenario is
`courses/kafka/scenarios/orders/`; the broker controller is
`server/benchtop/engines/kafka/controller.py`.

The lab is one Kafka 4.3.2 cluster in KRaft mode: three dedicated controllers (node ids
101-103) and three brokers (1-3), every topic replicated three times with
`min.insync.replicas=2`, SASL/SCRAM-SHA-512 on every client listener and the
`StandardAuthorizer` with no access unless an ACL grants it. Next to it run a Connect
worker (distributed, Kafka 4.3.2, FileStream connectors on the plugin path), a schema
registry (Apicurio Registry 3.4.0 through its Confluent-compatible API,
`/apis/ccompat/v7`) and VictoriaMetrics.

## Learner outputs

| Lesson kind | Learner submits | Language / format | Entry point | Merged with |
|---|---|---|---|---|
| code (Python) | a program | Python 3.13 with confluent-kafka 2.16.2 (librdkafka 2.16.0, `[avro,schemaregistry]`) | `main.py` | `kafkalab.py` (helper), `client.properties`, `ca.pem`, and the lesson's support files (`.avsc`, `.jsonl`, `.py`) |
| code (Java) | a single-file program, class `App` | Java 21, `kafka-clients` and `kafka-streams` 4.3.2 from the Kafka install | `App.java` | `client.properties`, `ca.pem`, support files |
| task | a shell script that uses the Kafka CLI | POSIX sh, the Kafka 4.3.2 `bin/*.sh` tools on `PATH` | `main.sh` | `client.properties` (use it with `--command-config`), `ca.pem` |
| config | a connector configuration | JSON: a flat config map, or `{"config": {...}}` | `connector.json` | the run's scoping: the name, topics, files, consumer group and credentials (see Execution) |
| quiz | answers | options or free text | none: graded from the answer key | nothing |
| experiment | a hypothesis choice and answers about the measurement | options, `ratio`, `value` and `outcome` questions | none: graded against this run's samples | the experiment's own measurements |
| incident | when, where, what and evidence | timestamps, options, free text, metric queries | none: graded against the drill's fault | the shared scenario |

## Execution

| Kind | Command | Environment | Sandbox and limits | Timeout |
|---|---|---|---|---|
| code (Python) | `python main.py` | `KAFKA_BOOTSTRAP`, `KAFKA_USERNAME`, `KAFKA_PASSWORD` (the run's SCRAM user), `KAFKA_PREFIX` (`run-<id>.`), `TOPIC_<NAME>` and `GROUP_<NAME>` for every declared topic and group (`TOPIC` and `GROUP` for the first), `SCHEMA_REGISTRY_URL`, `KAFKA_SSL_BOOTSTRAP`, `KAFKALAB_SINK_URL`, `RUN_ID`, `KAFKALAB_ATTEMPT`, `KAFKALAB_INSTANCE`, plus `kafka.env` | the runner sandbox: non-root, temp working dir, memory limit (`runtime.memory_mb`, 768 MB by default), no network except the lab | `runtime.timeout`, 30 s by default |
| code (Java) | `java -Xmx<half> -XX:+UseSerialGC -cp "$KAFKA_HOME/libs/*:." App.java` | as Python, plus `KAFKA_HOME` | as Python; the heap is capped instead of the address space; 1024 MB by default | as Python |
| task | `sh main.sh` | as Java; `KAFKA_HEAP_OPTS` and `KAFKA_JVM_PERFORMANCE_OPTS` keep each CLI JVM small | as Java | as Python |
| config | `PUT /connectors/run-<id>.<connector>/config` on the Connect worker | the name gets the run prefix; `topic`, `topics` and `errors.deadletterqueue.topic.name` get the prefix; `file` is placed in the run's directory on the worker; `consumer.override.group.id` defaults to `run-<id>.connect-<connector>`; producer, consumer and admin overrides carry the run's SCRAM credentials (`connector.client.config.override.policy=All`) | the worker's own JVM; the connector runs as the run's user, so its ACLs bound it | `runtime.timeout`: the lab polls the status until the tasks run or fail and settle |
| quiz, experiment, incident | none | none | none | none |

Lessons shape a run with these front-matter keys:

- `runtime`:
  - `language`: `python`, `java` or `shell`.
  - `timeout`, `memory_mb`.
  - `instances: N`: N copies at once, output lines tagged `[n]`.
  - `stagger_s`.
  - `crash: {after_s, instances: [1]}`: SIGKILL at `after_s`, then start that copy once more.
  - `restarts: N`: start again after any exit.
  - `restart_delay_s`.
- `kafka.topics`: each topic has `name`, `partitions`, `replication`, `config`, `create: false` (the learner creates it), and `seed`.
  - A seed is `count` with `key`, `value`, `headers`, `partition` and `timestamp` as Python f-string templates over `i`, `n`, `rng`, `run`, `now_ms`.
  - Or a seed is `file: <support .jsonl>`.
  - Add `transaction: commit | abort | open` to write the seed in a transaction. `open` leaves a hanging transaction for the whole run.
  - `format: registry` with `schema: <support .avsc>` writes Avro records through the registry.
- `kafka.groups`: names, or `{name, commit: {topic: end | start | N | {partition: N}}}` to commit offsets before the run.
- `kafka.watch`: groups whose membership and assignment the lab records every 0.4 s.
- `kafka.during`: steps at `at_s` while the program runs:
  - `produce` (a seed spec plus `topic`).
  - `join: {group, hold_s, assignor, protocol}`: one more member, a real rebalance.
  - `add_partitions: {topic, total}`.
  - `topic_config: {topic, set, delete}`.
  - `quota: {producer_byte_rate | consumer_byte_rate | request_percentage}`, or `null` to lift it. This throttles the run's user only: a slow broker for this run that makes short delivery timeouts expire.
- `kafka.registry`, `kafka.tls`, `kafka.files` (support files copied into the run's Connect directory), `kafka.env`, `kafka.connector` (the connector's name), `kafka.settle_s`, `kafka.check_wait_s`.
- `_setup.py`: a hidden support file with `async def setup(run, lc, lesson)` for set-up the keys above cannot express, such as extra principals in `run.seeded["users"]`.

`kafkalab.py`, shipped with every Python run:

- `client_config(**overrides)`: the run's connection settings. Keyword names use `_` for `.`, except callbacks such as `stats_cb`.
- `topic(name)` and `group(name)`: the run-scoped names.
- `sink(row)`: stores a row in the run's sink. It stands in for a database or an email, so checks can count side effects across crashes and restarts.
- `sink_rows()`.
- `work(ms)`: simulated processing time.
- `report_stats(json)`: forwards librdkafka statistics to the `stats` check.

## Observable state

| Source | Read by | Latency | Attribution |
|---|---|---|---|
| program stdout and stderr | runner stream into `run.output` | 0 s | one stream per run; lines tagged `[n]` per instance |
| exit codes | runner `exit` events, one per start | 0 s | per run, per start |
| records on the run's topics (keys, values, headers, partitions, offsets, timestamps; read_committed or not) | `KafkaAdmin.read` as `User:admin` from log start to the end | under 1 s after the write is acknowledged | topic names under `run-<id>.` |
| offsets: log start, high watermark, last stable offset, for-time | Admin `list_offsets` | 0 s | run-prefixed topics |
| consumer groups: state, protocol, assignor, members and assignments, committed offsets | Admin `describe_consumer_groups`, `list_consumer_group_offsets` | 0 s | run-prefixed group ids |
| group membership history | the lab's watcher (`kafka.watch`), every 0.4 s | 0.4 s | per run |
| topic metadata and configs | Admin `describe_topics`, `describe_configs` | 0 s | run-prefixed topics |
| the sink | `POST /api/kafka/sink/{token}` from `kafkalab.sink` | 0 s | the run's capability token |
| client statistics | `POST /api/kafka/stats/{token}` from `kafkalab.report_stats` | `statistics.interval.ms` | the run's token |
| registry subjects, versions, schemas, compatibility | the registry's `/apis/ccompat/v7` API | 0 s | run-prefixed subjects (`run-<id>.<topic>-value`) |
| connector and task state, task traces | Connect REST `/connectors/{name}/status` | about 1 s | run-prefixed connector names |
| files a sink connector wrote | the run's directory on the worker (`connect-files/run-<id>/`) | the connector's flush interval | per-run directory |
| access as another principal | the checker produces or reads with that principal's credentials | 0 s | run-scoped users |
| the scenario's Kafka state (offsets, lag, members, rebalances per topic and group) | the engine's exporter at `/api/kafka/metrics`, scraped by VictoriaMetrics every 5 s | 5 to 10 s | scenario topics and groups (anything not `run-*`) |
| the scenario's services (events per service, provider latency, dashboard revenue and freshness, warehouse rows, trial measurements) | `orders:8090/metrics`, scraped every 5 s | 5 to 10 s | the shared scenario |
| the console (read-only CLI for incidents) | `POST /api/courses/kafka/lessons/{pack}/{slug}/console` (course-scoped; the S3 engine owns the generic path): an allowlist of read-only `kafka-*` tools and `curl` GET to Connect and the registry | the tool's own runtime | the shared scenario |

## Check types

These names are the only valid `type:` values in lesson checks
(`lint_lessons.py --adapter` enforces it). Quiz, experiment and incident lessons are
graded from their questions and use "none: graded from the answer key" as their
execution path. Count parameters take a number (exactly), `{min, max}` or a string such as
`">=200"`. Field paths are `key`, `value`, `partition`, `offset`, `timestamp`,
`header:<name>` or a dotted path into the JSON value (`order_id`, `payment.amount`).

| Type | Parameters | Passes when | Failure message example |
|---|---|---|---|
| `records` | `topic`, `isolation`, `where`, `count`, `keys`, `keyed`, `unique`, `sequence` + `from`/`to`, `one_partition_per_key`, `ordered_by`, `partitioner: murmur2`, `headers`, `fields`, `timestamp_from`, `format` (`json`, `registry`, `utf8-key`), `max_partition_share`, `in_output` | the topic's records satisfy every property given | "`orders` holds 18 matching record(s); expected exactly 20." |
| `compare` | `topic`, `field`; `other` + `other_field`, or `sink: true` + `sink_field`; `isolation`; `allow_empty` | the two sides hold the same values of the field, one-to-one (an empty `topic` fails unless `allow_empty`) | "3 value(s) of `order_id` are in `orders` but not in the sink, for example `o-17`." |
| `topic` | `topic`, `exists`, `partitions`, `replication`, `config`, `set_on_topic` (each `config` key must be set on the topic, not inherited from the broker); or `only: [names]` | the topic exists as described, or no stray topics are under the run prefix | "The run left topic(s) nobody asked for: `payments-retry`." |
| `offsets` | `topic`, `stable`, `log_start`, `end` | log start, log end and the last stable offset are as described | "Partition 0 of `ledger`: the last stable offset is 40 and the log end is 52, so an open transaction still holds read_committed consumers back." |
| `group` | `group`, `exists`, `committed` (`end`, per partition, or `seeded:<name>`), `members`, `protocol` (`classic`, `consumer`, `share`), `state`, `assignor`, `static`, `rebalances`, `stable_assignment` | the group is as described now, or its recorded history is | "`workers` has committed offset 40 on `jobs` partition 2 (60 behind the end); expected 100." |
| `sink` | `where`, `count`, `unique`, `ordered_by` + `key`, `attempts` | the rows the program stored satisfy every property | "4 `order_id` value(s) were stored more than once, for example `o-3`." |
| `report` | `fact` (`earliest`, `latest`, `lso`, `lag`, `committed`, `for_time`, `seeded`), `topic`, `group`, `field`, `key` | a JSON object the program printed matches what the checker measures | "You printed 120 for partition 1; its high watermark is 134." |
| `schema` | `subject` or `topic`, `versions`, `fields`, `compatibility` | the registry holds the subject as described | "`orders-value` has 1 version(s); expected 2." |
| `connector` | `connector` (defaults to the lesson's `kafka.connector`), `state`, `tasks`, `wait_s` | the connector and its tasks are in the state, within the wait | "`to-file` is RUNNING with task(s) `FAILED`: Tolerance exceeded in error handler" |
| `file` | `file`, `lines`, `contains`, `wait_s` | the file a sink wrote in the run's directory has the lines or text | "`out.txt` has 0 line(s); expected exactly 5." |
| `stats` | `client` (`producer`, `consumer`), `path` (dotted, `*` for any key), `agg`, `value` | the last statistics report the program sent matches | "The client's statistics show `topics.*.batchcnt.avg` = 1." |
| `access` | `as` (`run` or a principal from set-up), `topic`, `op` (`write`, `read`), `allowed` | the operation is allowed or refused as expected | "Write to `run-ab.audit` as `run-ab-auditor` was allowed." |
| `output` | `contains`, `regex`, `not_contains`, `not_regex`, `lines` + `line_regex`, `unique_lines`, `json`, `number`, `stream` | the program's output matches | "No line of output has the expected form." |
| `exit` | `code`, `nonzero`, `within_s` | the program exited as expected | "The program exited 1: KafkaException: _MSG_TIMED_OUT" |

## Scenario

- **Components:** the order platform, `courses/kafka/scenarios/orders/app.py`, running as `User:admin` against the lab cluster.
  - Topics:
    - `orders`: 6 partitions, Avro through the registry, keyed by order id.
    - `order-updates`: 6 partitions, JSON status events.
    - `ledger-entries`: 3 partitions, transactional.
    - `shipments`: 3 partitions.
  - Services:
    - `checkout` produces Avro orders and a `created` update. It is the load generator.
    - `payments` is a three-member cooperative-sticky group on `orders`. It calls a payment-provider stub, writes `paid` updates and counts duplicate charges.
    - `notifications` (group `notifications`; the `notifications-group-renamed` fault moves it to `notifications-v2`, and its reset deletes that group) sends an email for every order.
    - `ledger` is a transactional consume-process-produce from `order-updates` into `ledger-entries`.
    - `dashboard` reads `ledger-entries` with read_committed and shows revenue.
    - `fulfilment` is a Kafka Streams app in Java. It joins `created` and `paid` updates within two minutes into `shipments`.
    - `warehouse-sink` is a FileStreamSink connector writing `shipments` to the warehouse file, a stand-in for a database table.
    - `partner-api` is a Java service that writes partner orders' updates.
  - Two lab services:
    - `lab` runs experiment trials on its own `trial-*` topics and publishes `orders_trial{trial,metric}`.
    - `cluster` is the broker controller.
- **Background traffic:** `checkout` at 4 orders per second (`scenario.default_rps`, up to 20). A quarter of orders come from partners.
- **Reset:** the course runtime posts `{"reset": true}` to every service's `/_chaos`, the load generator included. Each service heals its own fault and reports a step with `ok`:
  - `payments`: provider latency back to 40 ms.
  - `checkout`: stop the bulk import.
  - `notifications`: restore the service.
  - `ledger`: abort the hung transaction and wait until the last stable offset reaches the end.
  - `payments` (poison record): skip unreadable records and commit past them.
  - `warehouse-sink`: re-PUT the configuration with `errors.tolerance=none`, restart failed tasks and stop the express producer.
  - `partner-api`: stop it.
  - `lab`: stop the trial and delete its topics.
  - `cluster`: start every broker and wait until each is back in the cluster metadata.

  A step that fails makes the reset report `ok: false` with the step named.

## Fault catalogue

Faults are bodies posted to `/api/courses/kafka/scenario/services/<service>/chaos`.
Lesson faults expire after the course's fault TTL; a drill's faults end with the drill.
Every fault leaves the Kafka cluster and the course's exporter untouched, except
`broker-down`, which only the controller applies and which never touches the API or
VictoriaMetrics.

| Fault | Parameters | Injected by | Removed by | Time limit | Evidence |
|---|---|---|---|---|---|
| `ledger-txn-hang` | none | `ledger` `{"hang": true}`: a reconciliation run opens a transaction on every partition of `ledger-entries` and never ends it (`transaction.timeout.ms` 900000) | `ledger` `{"reset": true}` aborts it | fault TTL, or the drill's end; the broker would abort it after 15 min | `kafka_partition_high_watermark - kafka_partition_last_stable_offset` grows on `ledger-entries`; `dashboard` lag grows; `orders_dashboard_last_update_seconds` stops; `kafka-transactions.sh find-hanging` lists it |
| `provider-latency` | `provider_latency_ms` (e.g. 2500) | `payments` `{"provider_latency_ms": 2500}`: each batch of 5 takes longer than `max.poll.interval.ms` (10 s) | `{"reset": true}` (40 ms) | fault TTL, or the drill's end | `kafka_group_rebalances_total{group="payments"}` rises; `orders_events_total{service="payments",event="duplicate_charges"}` rises; `orders_provider_latency_ms` |
| `tenant-hot-key` | `bulk_import: {seconds, rate}` | `checkout` `{"bulk_import": {"seconds": 900, "rate": 40}}`: a bulk import keyed by tenant `acme` | `{"reset": true}` stops it | `seconds`, at most the drill's end | `kafka_group_lag{group="payments"}` high on one partition; `kafka_partition_high_watermark` rate concentrated on that partition |
| `notifications-group-renamed` | `renamed: true`, `down_s` (90) | `notifications` `{"renamed": true, "down_s": 90}`: down for `down_s`, then back with a renamed `group.id` and `auto.offset.reset=latest` | `{"reset": true}` restores the old group | fault TTL, or the drill's end | a new group appears in `kafka_group_members`; `orders_events_total{service="notifications",event="emails_sent"}` gap; the old group's committed offsets stop |
| `incompatible-schema-record` | none | `checkout` `{"bad_schema_record": true}`: one record whose schema was registered under the wrong subject, so the `orders-value` compatibility check never ran | `checkout` `{"reset": true}` (payments skips the record and commits past it) | fault TTL, or the drill's end | `kafka_group_lag{group="payments"}` grows on one partition only; `orders_events_total{service="payments",event="deserialization_errors"}`; the record at the committed offset has an unknown schema id |
| `partner-partitioner-mismatch` | none | `partner-api` `{"release": true}`: the Java service writes partner orders' updates with murmur2, the Python services with librdkafka's default partitioner | `partner-api` `{"reset": true}` stops it and deletes its group | fault TTL, or the drill's end | partner orders' `created` and `paid` on different partitions of `order-updates`; `shipments` gets no rows for partner orders while `orders_events_total{service="payments",event="charged"}` keeps rising; the `fulfilment` consumer group lag stays low |
| `sink-drops-plain-json` | none | `warehouse-sink` `{"drop_plain_json": true}`: the sink is redeployed with `errors.tolerance=all` and no dead letter queue, and an express producer writes plain JSON to `shipments` | `{"reset": true}` re-PUTs the original config and stops the producer | fault TTL, or the drill's end | `orders_warehouse_rows` falls behind the `shipments` high watermark; the connector is RUNNING; the task's skipped-record metric |
| `broker-down` | `broker_kill: N` | `cluster` `{"broker_kill": 2}` (the controller) | `cluster` `{"reset": true}` starts every broker and waits until it is back in the cluster | the experiment's recovery window, or the fault TTL | under-replicated partitions (`kafka_partition_isr` below 3); leaders move; `acks=all` writes keep working with two replicas in sync |
| `trial` | `trial: <name>`, the trial's parameters | `lab` `{"trial": "adding-partitions", ...}` | `lab` `{"reset": true}` stops the trial and deletes its topics | the experiment's window, or the fault TTL | `orders_trial{trial="<name>",metric="..."}` |
| `run-throttle` | `quota: {producer_byte_rate}` | a `kafka.during` step on one run (the run's user only) | a later `quota: null` step, and always at purge | the run | `_MSG_TIMED_OUT` delivery reports in the program; missing sequence numbers |
| `run-crash` | `runtime.crash: {after_s}` | the engine SIGKILLs the program | the program is started again | the run | duplicates or gaps in the sink; group rebalances in the watch history |
| `run-rebalance` | `join: {group, hold_s}` | a `kafka.during` step: one more member joins the run's group | the member leaves after `hold_s` | the run | group history: assignment changes |

## Isolation

- **Per run:** a SCRAM-SHA-512 user `run-<id>` with prefixed ACLs on everything under `run-<id>.`, plus cluster `IDEMPOTENT_WRITE` and `DESCRIBE`.
  - The ACLs are ALL on topics, groups and transactional ids. Writing anywhere else fails with `TOPIC_AUTHORIZATION_FAILED`.
  - No run gets CLUSTER_ACTION, which `kafka-transactions.sh abort` needs to write an abort marker (it would let one run end another's transactions). Shell runs get a `bin/kafka-transactions.sh` first on `PATH`: `abort` goes to `POST /api/kafka/txn-abort/{token}`, which runs the real command as admin for a partition under the run's prefix only; every other subcommand is the real tool.
  - The run also gets run-prefixed registry subjects, a run-prefixed connector and a run directory on the Connect worker.
  - Purge, when the run ends plus its keep period, deletes topics, groups, registry subjects, connectors, the run directory, the user and its ACLs and quotas. It also kills holder processes.
  - A sweeper runs every `BENCHTOP_KAFKA_KEEP_S` (600 s) and removes orphaned `run-*` users, topics and groups.
  - All librdkafka work of the API runs in worker processes. A broker kill that aborts one costs a retry, not the API.
- **Shared on purpose:** the order platform and its faults, which expire after the course's fault TTL; drills, whose faults end with the drill; experiment trials, on their own `trial-*` topics; and the brokers themselves, which only the controller stops and the reset restarts.
- **Controller operations:** `POST /broker/{kafkaN}/{kill|start}`, `/_chaos` (`broker_kill`, `reset`), `/_stats`. Each driver:
  - Local: `scripts/lab.sh kill N` and `start N`, with status from the pid file and `/proc`.
  - Docker: the Engine API over `/var/run/docker.sock`. `kill` sends SIGKILL to container `<project>-kafkaN-1`; `start` starts it.
  - Kubernetes: the broker's StatefulSet (`benchtop.dev/node=kafkaN`). `kill` scales it to 0 and deletes the pod with grace period 0; `start` scales it to 1.

  After `start`, every driver waits until the broker is back in the cluster metadata.

## Spike

Command (after `scripts/lab.sh up`, the API and the scenario started with `scripts/lab-env.sh`):

```text
python courses/kafka/scripts/spike.py
```

Output:

```text
1. submit: kafka-basics/first-records, solution then starter
kafka-basics/first-records solution: 3/3 pass, exit 0, 15s
  [pass] written: `greetings` holds 20 record(s), as expected.
  [pass] read: `greetings` holds 20 record(s), as expected.
  [pass] clean: The program finished without an error.
kafka-basics/first-records starter: 1/3 pass, exit 0, 9s
  [fail] written: `greetings` holds 0 matching record(s); expected exactly 20.
  [fail] read: `greetings` holds 0 matching record(s); expected at least 1.
  [pass] clean: The program finished without an error.

2. observe the scenario before the fault: dashboard lag 15, high watermark minus last stable offset 0

3. inject ledger-txn-hang: True
   evidence after 40 s: dashboard lag 198, high watermark minus last stable offset 198

4. reset: {'ok': True}
   after 30 s: dashboard lag 22, high watermark minus last stable offset 0
```

The isolation spike (a run user writing outside its prefix) printed
`TOPIC_AUTHORIZATION_FAILED`. A registry spike registered an Avro schema through
`/apis/ccompat/v7`, read records framed with magic byte 0 and schema id 1, and saw an
incompatible second version refused with HTTP 409. Probes of each run kind passed with
their solutions and failed with their starters:

- Java producer.
- CLI task.
- FileStreamSink config.
- Two instances with a SIGKILL and restart.
- A throttled run.
