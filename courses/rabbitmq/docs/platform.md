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
| `lessons/amqp/` | the AMQP model: exchanges, bindings, acks, confirms, permissions (16 lessons) |
| `lessons/reliability/` | DLX, TTL, retries, max-length, idempotency, client recovery |
| `lessons/classic-queues/` | the queue process, storage, paging, mirroring, sync, promotion, placement |
| `lessons/operations/` | cluster formation, what's replicated, partitions, alarms, the CLI |
| `lessons/observing/` | Prometheus endpoints, PromQL, logs, dashboards, alerts |
| `lessons/scale/` | PerfTest, confirms and prefetch for rate, connections, flow control, capacity |
| `lessons/incidents/` | 8 capstone incidents on the live pipeline |
| `scenarios/pipeline/` | the orders → billing/shipping/email/reporting services that drills break |
| `backends/victoriametrics/` | the metrics backend, scrape config and the Grafana overview dashboard |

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

## Multi-user and deployment

| Requirement | How this course meets it |
|---|---|
| Per-user isolation | each run gets its own vhost and broker user, `ws-<user>-<lesson>` (`server/benchtop/engines/rabbitmq/workspaces.py`); the credentials handed to learner code reach only that vhost; a run's vhost is kept 600 s after it ends (`runs.py`, `KEEP_VHOST_S`), then deleted; the reaper (`Workspaces.reap`) removes sandboxes idle for 1200 s (`BENCHTOP_RABBITMQ_SANDBOX_IDLE`) and orphans older than 600 s |
| Shared scenario | one order pipeline (`scenarios/pipeline`) on the shared three-node cluster; lesson faults expire after `BENCHTOP_FAULT_TTL` (900 s); `BENCHTOP_SCENARIO_CONTROL=admins` restricts injecting to admins; one drill runs at a time |
| Controller | the only component that touches nodes: a fixed verb list, argv only (`controller.py`); Docker driver through the socket in Compose (`controller_docker.py`); Kubernetes driver (`controller_k8s.py`) scales the rmq StatefulSets, deletes pods, `SIGSTOP`s through exec and labels pods `benchtop.dev/net=isolated`; its Role in `deploy/helm/benchtop/templates/controller.yaml` grants only pods, pods/exec, pods/log, statefulsets, services, configmaps and PVCs |
| Arbitrary UID | the Benchtop image's `/app/data` and workspaces are group 0 and group-writable (`Dockerfile`); the chart sets no `runAsUser`; the rmq nodes keep data in a PVC |
| Routes | the site has a Route; the management UI is reached through `BENCHTOP_RABBITMQ_PUBLIC_MGMT_URL` (a Route, or a port-forward as `NOTES.txt` prints); Grafana through `backendRoutes.expose` and `GRAFANA_PUBLIC_URL` |
| NetworkPolicies | the runner may reach only the api, the Collector, the Signal Shop, AMQP 5672 and DNS; rmq nodes accept only this release's pods, the pods the controller starts (sandbox nodes, PerfTest) and the OpenShift router on 15672 for the management Route; a deny-all policy selects pods labelled `benchtop.dev/net=isolated` for the disconnect fault (`deploy/helm/benchtop/templates/networkpolicies.yaml`) |
| Auth | open, local accounts or LDAP from the platform (`server/benchtop/auth.py`, `ldap_auth.py`); covered by `server/tests/test_auth.py` and `test_ldap.py`; admins from `BENCHTOP_LDAP_ADMIN_GROUP` or the bootstrap account |
| Recovery | after an unclean stop of all three nodes, classic mirrored queues can be left with no synchronised mirror and the cluster hangs on boot: start the node that stopped last first (`rabbitmqctl force_boot` on it if that is unknown), then the others; then a scenario reset re-creates the pipeline's topology and moves queue leaders home |

## Smoke lesson

`amqp/first-message`: the starter publishes nothing, so it fails "queue `hello`
has a message". The solution passes all checks (`scripts/test_lessons.py amqp/first-message`).
