# Platform: Apache Kafka 4.3 (KRaft) with confluent-kafka and the Java clients

## Decision

The course runs on Benchtop's shared platform: the catalog, the React UI, the runner,
accounts and progress, quizzes, query lessons and the drills engine for experiments and
incidents. The other engines grade telemetry, a RabbitMQ broker, a cluster or an S3
store. This one grades what happened **on a Kafka cluster**, so the new parts are an
engine (`server/benchtop/engines/kafka/`), a lab cluster and a scenario:

- **A real cluster.** Kafka 4.3.2 in KRaft mode: three controllers (`kafka-ctl1..3`,
  node ids 101 to 103) and three brokers (`kafka1..3`), started by one script
  (`deploy/kafka/node.sh`). Brokers listen on 9092 (SASL_PLAINTEXT, SCRAM-SHA-512), 9094
  (SASL_SSL with a lab CA) and 9091 (inter-broker). The standard authorizer is on and
  `allow.everyone.if.no.acl.found` is off, so every run proves its ACLs. Kafka Connect
  (FileStream connectors), Apicurio Registry 3.4 (Confluent-compatible API at
  `/apis/ccompat/v7`) and VictoriaMetrics complete the lab. Karapace was the first choice
  for the registry and was dropped (see [`environment.md`](environment.md)).
- **Per-run isolation.** Each run gets a SCRAM user `run-<id>` with prefixed ACLs on
  `run-<id>.` for topics, groups and transactional ids, and topics seeded from the
  lesson's `kafka:` block (`runs.py`). Programs see `KAFKA_*` environment variables and
  the `kafkalab` helper (Python and Java). Runs are purged `BENCHTOP_KAFKA_KEEP_S`
  seconds after they end, and a sweeper removes anything a crashed API left behind.
- **librdkafka out of process.** A broker kill can make librdkafka abort the process
  that holds a client (`rd_kafka_enq_once_del_source_return` assertion). The API never
  holds one: admin work runs in a spawn-context process pool that is rebuilt when a
  worker dies (`admin.py`), and long-held clients (an open transaction, an extra group
  member) run in holder subprocesses (`holder.py`).
- **Checks observe, they don't trust.** Checks read the run's topics and groups as the
  admin, read records with the right deserializer and isolation level, compare what
  was produced with what the program stored through `kafkalab.sink`, try access as the
  run's user, ask the registry and Connect, and read the files a sink connector wrote
  (`checks.py`). A program's own claims are graded only by `report` checks, which
  re-measure what it reports.
- **Faults on the cluster.** A broker controller (`controller.py`) stops and starts
  brokers: the local driver signals the lab's processes, the Docker driver stops the
  Compose container, the Kubernetes driver scales the broker's StatefulSet to 0 and back.
  Faults within one run (a throttle quota on the run's user, killing the program, an
  extra group member) are engine steps, so they never touch other learners.

## Start

```bash
./benchtop up                 # includes the Kafka lab, the order platform, VictoriaMetrics and Grafana
open http://localhost:8000    # the course
```

Grafana (`http://localhost:3000`) has the *Kafka · order platform* dashboard under
**Apache Kafka**. To work on lessons without Docker:

```bash
bash courses/kafka/scripts/lab.sh up        # controllers, brokers, Connect, registry, VictoriaMetrics
. courses/kafka/scripts/lab-env.sh          # BENCHTOP_KAFKA_* for a local API
python3 courses/kafka/scenarios/orders/app.py &
(cd server && BENCHTOP_COURSES=kafka BENCHTOP_RELOAD=true python3 -m benchtop api)
```

`lab.sh kill N` and `lab.sh start N` stop and start broker N; `lab.sh down` stops
everything.

## Content

| Folder | Holds |
|---|---|
| `lessons/kafka-basics/` | the log: records, keys and partitions, offsets, replication, the CLI, ordering |
| `lessons/kafka-producing/` | producers: acks, idempotence, batching, compression, partitioners, delivery timeouts |
| `lessons/kafka-consuming/` | consumers and groups: the poll loop, commits, rebalancing, lag, static membership, share groups |
| `lessons/kafka-eos/` | delivery guarantees: duplicates, idempotent sinks, transactions, read_committed, zombies |
| `lessons/kafka-data/` | data: Avro and the schema registry, compatibility, compaction, retention, Connect, error handling |
| `lessons/kafka-streams/` | Kafka Streams in Java: topologies, state stores, windows, joins, testing, exactly-once |
| `lessons/kafka-production/` | running clients in production: security, quotas, monitoring, tuning, upgrades, capacity |
| `lessons/kafka-incidents/` | capstone incidents on the order platform |
| `scenarios/orders/` | the order platform: checkout, payments, notifications, fulfilment (Streams), ledger, dashboard, warehouse sink, partner-api, lab trials |
| `backends/victoriametrics/` | the metrics backend and the order platform dashboard |
| `deploy/` | the node script, the Connect worker config, the registry settings, the lab CA, scrape jobs |
| `server/benchtop/engines/kafka/` | the engine, check types, run lifecycle, console, broker controller, exporter |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| code (Python, Java, shell) | editor + output + the run's topics, consumer groups (with assignment history) and sink rows | checks against the cluster, the records, the sink, the registry, Connect and access attempts |
| config | a JSON connector config, deployed to Connect for the run | `connector`, `file`, `records` checks |
| quiz | multiple choice and free text | answers |
| experiment | the order platform or a lab trial, with a fault during a measured window; Grafana | `value`, `ratio`, `outcome` questions on VictoriaMetrics samples |
| incident | the order platform with a fault at a random time; Grafana, Explore and a read-only console of `kafka-*` tools | time, diagnosis and an evidence query against VictoriaMetrics |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| records, topic, offsets | the run's topics: records with keys, headers, partitions, deserialized values; topic configs; end and committed offsets | `server/benchtop/engines/kafka/checks.py` |
| group | the run's consumer groups: state, protocol, members, assignment history while the program ran | `checks.py` |
| sink, compare | rows the program stored with `kafkalab.sink`, and those rows against what was produced (duplicates, gaps, order) | `checks.py` |
| schema | subjects, versions and compatibility in the registry | `checks.py` |
| connector, file | the run's connector status and config in Connect, and the file a sink wrote | `checks.py` |
| access | what the run's user may and may not do now | `checks.py` |
| stats, report | librdkafka statistics the program sent; numbers the program reports, re-measured | `checks.py` |
| output, exit | the program's output and exit code | `checks.py` |

The reference for authors is [`adapter.md`](adapter.md).

## Runner isolation

| Control | Setting |
|---|---|
| User | the runner's unprivileged user, all capabilities dropped |
| Credentials | the run's own SCRAM user, which owns only `run-<id>.*` topics, groups and transactional ids |
| Network | the brokers' 9092 and 9094, the schema registry and the API. Never the controllers' quorum port (PLAINTEXT, peers are superusers) or Connect's REST API |
| Limits | CPU, address space (Python) or heap (Java, `-Xmx` half of `memory_mb`), 256 processes, `runtime.timeout` up to `BENCHTOP_RUN_TIMEOUT` |

The incidents' console runs fixed, read-only CLI tools as the admin: describe and list
only, an allowlist of flags, argv (no shell), a timeout, and GET-only `curl` to Connect
and the registry.

## Multi-user and deployment

| Requirement | How the Kafka course meets it |
|---|---|
| Per-user isolation | each run gets a SCRAM user and prefixed ACLs on `run-<id>.`; topics, groups, connectors, quotas and holder processes are purged after `BENCHTOP_KAFKA_KEEP_S`, and a sweeper removes leftovers |
| Shared scenario | one order platform per deployment; faults go through the platform's scenario API, expire after `BENCHTOP_FAULT_TTL`, and reset re-applies the healthy settings (aborts an open transaction, re-PUTs the sink config, starts stopped brokers) |
| Controller | `kafka-controller`: kill and start a broker. Local driver (processes), Docker driver (Compose containers, the only service with the Docker socket), Kubernetes driver (scales `benchtop.dev/role=kafka-broker` StatefulSets; a Role allows only that and deleting the pod) |
| Arbitrary UID | the order platform and the controller run from the Benchtop image; the Kafka image needs a writable data volume (OpenShift's fsGroup, or `fsGroup: 1000` on other clusters); run directories and the warehouse file are made world-writable because Connect writes them under its own UID |
| Routes | learners open Grafana and Explore through the existing Grafana route (`BENCHTOP_KAFKA_GRAFANA_URL`); the cluster, Connect and the registry are in-cluster only |
| NetworkPolicies | the runner reaches the brokers' client ports and the registry; brokers, Connect and the registry accept only this release's pods; the quorum port accepts only Kafka nodes |
| Auth | the platform's (LDAP or local accounts); scenario control can be limited to admins |
| Secrets | the admin's SCRAM password is generated once into the `<release>-kafka` Secret; run passwords are random per run |
| Recovery | `lab.sh start N` (or scaling the StatefulSet back to 1) restarts a stopped broker; resetting the scenario aborts a hung transaction; purging is idempotent and the sweeper deletes `run-*` topics, groups and users with no live run |

Deployed by `compose.yaml` (`kafka-ctl1..3`, `kafka1..3`, `kafka-connect`,
`kafka-registry`, `kafka-orders`, `kafka-controller`) and the Helm chart
(`templates/kafka.yaml`, `courses.kafka.*` values).

## Smoke lesson

`kafka-basics/first-records`: the starter produces nothing and fails "the records are on
the topic"; the solution passes every check. The probe lessons used while building the
engine covered the other run kinds: a Java client, a shell script with the CLI tools, a
connector config, a program killed mid-run (restarted, duplicates in the sink), and a
throttle quota during the run (records lost with a 2 s delivery timeout, kept with 45 s).
