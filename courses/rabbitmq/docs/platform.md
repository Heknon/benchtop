# Platform: RabbitMQ 3.13 on classic queues

## Decision

The lab reuses the Signal Lab platform: the FastAPI server, the React UI, the plugin
loader, the run pipeline and the drills engine. The server package was renamed
`rabbit_lab` (settings `RABBIT_LAB_*`). Signal Lab grades captured telemetry. This lab grades
what the **broker** did, so the capture layer was rebuilt:

- every run gets its own vhost and user, with the **firehose tracer** on
  (`amq.rabbitmq.trace`), which gives exact per-run publish and delivery records
  (`events.py`);
- topology, queue state and node state are read from the management API at the
  end of the run (`broker.py`);
- a **controller** service, the only one with the Docker socket, does
  everything that needs the nodes themselves: stop, kill, pause or partition a node;
  `rabbitmqctl`; resource alarms; sandbox clusters; PerfTest (`controller.py`).

## Start

```bash
docker compose up -d          # rmq1..rmq3, lab, runner, controller, pipeline, victoriametrics, grafana
open http://localhost:8000    # the course
```

`http://localhost:15672` is the management UI (guest / guest) and
`http://localhost:3000` is Grafana. Set `RABBIT_LAB_RELOAD=true` to hot-reload lessons
while you write them.

## Content

| Folder | Holds |
|---|---|
| `plugins/lessons/amqp/` | the AMQP model: exchanges, bindings, acks, confirms, permissions (16 lessons) |
| `plugins/lessons/reliability/` | DLX, TTL, retries, max-length, idempotency, client recovery |
| `plugins/lessons/classic-queues/` | the queue process, storage, paging, mirroring, sync, promotion, placement |
| `plugins/lessons/operations/` | cluster formation, what's replicated, partitions, alarms, the CLI |
| `plugins/lessons/observing/` | Prometheus endpoints, PromQL, logs, dashboards, alerts |
| `plugins/lessons/scale/` | PerfTest, confirms and prefetch for rate, connections, flow control, capacity |
| `plugins/lessons/incidents/` | 8 capstone incidents on the live pipeline |
| `plugins/scenarios/pipeline/` | the orders → billing/shipping/email/reporting services that drills break |
| `plugins/backends/victoriametrics/` | the metrics backend, scrape config and the Grafana overview dashboard |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| code | editor + output + broker inspector | checks against the run's trace, topology and queue state |
| task | console (`rabbitmqctl`, `rabbitmq-queues`, `rabbitmqadmin`, `perf-test`) on a workspace vhost, or a 3-node sandbox cluster | topology, `node`, `access`, `console` checks against the live state |
| config | `rabbitmq.conf` editor; boots a one-node sandbox with it | `node` checks on `rabbitmq-diagnostics status` |
| query | PromQL / MetricsQL editor against VictoriaMetrics | the query's value, with `must_include` / `must_match` |
| quiz | multiple choice, `ratio` (graded against the run's samples), `time` | answers |
| experiment | live pipeline with baseline → inject (with `steps`) → recovery | the steady-state query and the questions |
| incident | live pipeline with a fault at a random time | evidence query, timeline and diagnosis questions |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| queue, exchange, binding, policy | topology after the run | `server/rabbit_lab/checks.py` |
| messages, sequence, stats, events, peak | firehose trace and drained messages | `checks.py` |
| spread, disjoint | how messages were spread over queues and consumers | `checks.py` |
| ledger | side-effect ledger the program writes to (duplicates, losses) | `checks.py`, `ledger.py` |
| node | node state from the controller (or a sandbox) | `checks.py` |
| console, access | the commands the learner ran, and what a workspace user can do | `checks.py` |
| output, exit | the program's output and exit code | `checks.py` |

The reference for authors is [`adapter.md`](adapter.md).

## Runner isolation

| Control | Setting |
|---|---|
| User | uid 10001 (`lab`), `no-new-privileges`, all capabilities dropped |
| Filesystem | read-only root, `/tmp` tmpfs |
| Limits | 1.5 CPU, 1 GiB, 256 PIDs per container. Per program: RLIMIT_CPU, RLIMIT_NPROC 256, timeout (`RABBIT_LAB_RUN_TIMEOUT`, 60 s) |
| Network | the compose network: the broker nodes (AMQP 5672, management 15672) with a per-run vhost and user. No published ports, no Docker socket |

The learner's broker user can reach only its own vhost. Console commands go
through the controller, which allows only listed verbs and adds `-p <vhost>`
to every vhost-scoped command (`workspaces.py`).

## Smoke lesson

`amqp/first-message`: the starter publishes nothing, so it fails "queue `hello`
has a message". The solution passes all checks (`scripts/test_lessons.py amqp/first-message`).
