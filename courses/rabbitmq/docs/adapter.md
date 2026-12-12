# Subject adapter: RabbitMQ 3.13

How learners interact with RabbitMQ in this course, what the checks read, and
which faults the lab can inject. The platform is Signal Lab's, with its
OpenTelemetry parts replaced by the broker-facing pieces described here.

## Learner outputs

| Lesson kind | Learner submits | Language / format | Entry point | Merged with |
|---|---|---|---|---|
| code | a publisher, consumer or both | Python 3.13 with `pika` 1.5 | `main.py` | nothing; the lesson's `setup` has already declared any topology and preloaded messages the starter assumes |
| task (console) | CLI commands, one per line, optionally prefixed with a node (`@rmq2 rabbitmqctl ...`) | `rabbitmqctl`, `rabbitmq-diagnostics`, `rabbitmq-plugins`, `rabbitmq-queues`, `rabbitmq-upgrade`, and lab verbs `lab stop|start|restart|kill <node>` | `commands.sh` | run in a workspace: the learner's vhost on the shared cluster, or a sandbox node or cluster started for the lesson |
| task (verify) | work done in Grafana | Grafana UI | none | verified through the Grafana API |
| config | a `rabbitmq.conf` | RabbitMQ new-style config (cuttlefish) | `rabbitmq.conf` | nothing: a sandbox node boots with exactly this file |
| query | a query | MetricsQL against VictoriaMetrics, which scrapes every node's `/metrics` and `/metrics/per-object` | query editor | nothing |
| quiz | answers | options, text, numbers | none: graded from the answer key | nothing |
| experiment | answers after watching the experiment | options, text | none: the experiment engine runs it | the shared scenario |
| incident | answers, a time and an evidence query | options, time, MetricsQL | none: the incident engine runs it | the shared scenario |

## Execution

| Kind | Command | Environment | Sandbox and limits | Timeout |
|---|---|---|---|---|
| code | `python main.py` | `AMQP_URL=amqp://run-<id>:<pw>@rmq1:5672/run-<id>`, `AMQP_NODES=rmq1,rmq2,rmq3`, `RUN_VHOST`, `LEDGER_URL=http://lab:8000/ledger/<run-id>` | runner container: non-root, read-only root, `cap_drop: ALL`, 1 GB, 1.5 CPU, 256 pids; network reaches only the cluster and the lab | 30 s by default, per-lesson `runtime.timeout` up to 90 s |
| task (console) | each line through the node agent (`POST /exec` on the node) or the controller (lab verbs) | `$VHOST` expands to the workspace vhost; `$NODE` to the default node | the node agent only runs the five RabbitMQ CLIs; the controller only acts on lab-owned containers | 60 s per command |
| config | the controller boots `rabbitmq:3.13-management` with the learner's file mounted as `/etc/rabbitmq/rabbitmq.conf` | sandbox name `sbx-<workspace>` | sandbox container: 1 GB memory limit, removed on reset or after 30 min | 90 s to boot |
| query | VictoriaMetrics `/api/v1/query` | none | read-only | 10 s |
| experiment, incident | timeline of faults applied to the scenario and the cluster | shared | one at a time; faults removed at the end, on abort, on stop, and on lab restart | lesson `duration_s` |

## Observable state

| Source | Read by | Latency | Attribution |
|---|---|---|---|
| Topology and queue state (exchanges, queues with arguments, policy, node, storage version, mirrors, message counts; bindings; policies; consumers) | management API `GET /api/{exchanges,queues,bindings,policies,consumers}/run-<id>` after the run, and every second during it for the inspector | topology immediate; counts within `collect_statistics_interval` (1 s in the lab) | the run's vhost |
| Message counters (published, confirmed, delivered, redelivered, acked, unroutable dropped and returned) | `GET /api/vhosts/run-<id>` `message_stats` | 1–2 s | the run's vhost |
| Broker events (connection, channel, consumer, queue, binding, policy created/closed) | the lab consumes `amq.rabbitmq.event` (`rabbitmq_event_exchange`) and keeps events whose `vhost` header is the run's | under 100 ms | `vhost` header |
| Messages left in queues | the lab drains queues the lesson names after the run, recording body, properties, headers and `x-death` | immediate | the run's vhost |
| Downstream side effects | the **ledger**: an HTTP endpoint in the lab (`$LEDGER_URL/apply`) that learner consumers call to "process" a message; the lesson configures failures, latency and poison ids per run | immediate | run id in the URL |
| Process output and exit code | runner stream | immediate | one stream per run |
| Node state (running, cluster members, alarms, memory limit, fd limit, feature flags, version) | node agent (`rabbitmq-diagnostics ... --formatter json`) and management API `GET /api/nodes` | immediate | workspace nodes |
| Metrics | VictoriaMetrics, scraping nodes every 5 s | 5–15 s | `vhost`, `queue`, `instance` labels |
| Experiment and incident state | the drills engine (fault start/end, steady-state samples) | immediate | activity id |

## Check types

| Type | Parameters | Passes when | Failure message example |
|---|---|---|---|
| queue | `where: {name, durable, exclusive, auto_delete, arguments, arguments_absent, policy, effective, node, storage_version, messages, ready, unacked, persistent, consumers, mirrors, synced_mirrors, mirror_count, synced_mirror_count, unsynced_mirror_count}`, `count` | enough queues in the run's vhost match | "No queue named `billing`. Queues in run-ab12: `biling`. Did you mean `biling`?" |
| exchange | `where: {name, type, durable, arguments}`, `count` | a matching exchange exists | "Exchange `orders` is `direct`, expected `topic`." |
| binding | `where: {source, destination, routing_key, arguments}`, `count` | enough bindings match | "`orders` → `email` is bound with `order.created`, so `order.created.eu` won't match." |
| policy | `where: {name, pattern, apply_to, definition}`, `applies_to: [queue names]`, `not_applies_to` | a matching policy exists and is the effective one on those queues | "Policy `limits` exists but `billing` is governed by `old` (priority 5)." |
| messages | `queue`, `where: {body, properties, headers, death_reason}`, `count` | messages drained from the queue match | "The DLQ holds 0 messages; 3 were rejected." |
| sequence | `source: queue|ledger`, `field`, `expect: {from, to}`, `lost`, `duplicates`, `order_by` | every expected sequence number seen within the loss and duplicate limits | "Lost 37 of 500 (first missing: 214). Duplicates: 0." |
| stats | `published`, `confirmed`, `delivered`, `redelivered`, `acked`, `unroutable_dropped`, `returned` (each a count or range) | the run's vhost counters are in range | "16,200 redeliveries in this run; at most 10 allowed." |
| events | `event` (e.g. `connection.created`), `count`, `where` | the number of matching broker events is in range | "Your code opened 200 connections; expected at most 1." |
| ledger | `applied: {each_once, ids, count}`, `attempts: {max, min_delay_ms}`, `order_by_key` | the side-effect log satisfies the conditions | "`ord-17` was applied twice (at 1.2 s and 3.4 s)." |
| node | `node`, `running`, `members`, `alarms`, `memory_limit`, `fd_limit`, `version`, `feature_flags: all_enabled` | node state matches | "rmq4 is running but is not a member of the cluster; it reports its own one-node cluster." |
| spread | `where` (as queue), `by` (default `node`), `max_share` | no group holds more than `max_share` of the matching queues | "`rmq1` has 6 of 6 queues (rmq1: 6)." |
| disjoint | `queues: [names]`, `field` (default `routing_key`) | no value of the field appears in two of the queues (drained messages) | "The same routing_key landed in more than one queue: `customer-7` in both `orders.1` and `orders.3`." |
| peak | `connections`, `channels`, `consumers`, or `queue` with `messages`/`ready`/`unacked`/`consumers` (each a count or range) | the highest value the lab saw while polling every second during the run is in range | "Up to 200 messages were unacked on `jobs` at once; at most 10 expected." |
| access | `user`, `password`, `actions: [{publish|consume|declare_queue|declare_exchange|bind|connect: name, expect: ok|denied}]` | the lab performs each action as that user in the workspace vhost and gets the expected result | "Publishing to `audit` as `ws-1.app` succeeded; it should be denied." |
| console | `regex`, `count`, `succeeded` (default true), `before` (a regex that must not have run first), `output_regex` | commands the learner ran in the console match | "You ran `sync_queue` before `list_queues`. Look before you act." |
| output | `contains`, `regex` | the run printed it | "Expected the nacked ids on stdout; saw none." |
| exit | none | exit code 0 | "The program exited with 1: ChannelClosedByBroker (406 ...)." |
| query | as in Signal Lab: `reference`, `must_include`, `must_match`, `mistakes`, `expect`, `tolerance` | the learner's MetricsQL matches the reference at the same instant | "Your query returns 3 series; the expected answer has 1." |
| backend | `verify: grafana_dashboard | grafana_alert_rule`, Grafana parameters | Grafana has the object | "No alert rule whose expression mentions `unroutable`." |
| quiz, outcome, time | Signal Lab's question kinds | answer key, experiment outcome, recorded fault start | "Too early. Look for where the line first leaves its usual band." |
| ratio (question) | `numerator: [from_s, to_s]`, `denominator: [from_s, to_s]` (seconds from the experiment's start), `options` with `min`/`max` | the option whose range holds this run's mean(numerator window) / mean(denominator window) | "This run measured 1.42× (16200 vs 11400). Compare the two plateaus." |

Experiments may also set `baseline_set` (applied at start), `steps: [{at: s, set: {...}}]` (timed changes) and `recovery_set`; incident timelines accept `after: s` (relative to the step before, whose time may be random). Config lessons boot a one-node sandbox with the learner's file and read `rabbitmq-diagnostics status` into the node check (dotted keys such as `vm_memory_high_watermark_setting.relative`). Workspace setups accept `after_publish` (topology applied after the preloaded messages, e.g. a mirroring policy that must find full queues). The console also runs `perf-test <flags>` against the workspace vhost (at most 60 s).

## Scenario

- **Components:** the **order pipeline** in vhost `pipeline`: `orders` publishes `order.created.<region>` events to topic exchange `orders`; three classic queues `billing` (home `rmq2`), `shipping` (home `rmq3`) and `email` (home `rmq1`), bound with `order.created.#`; consumer services `billing`, `shipping`, `email` (2 workers each) that apply each order to their own downstream; a `reporting` job; a policy `ha-pipeline` (`exactly 2`, automatic sync) on all three queues. All run as one Python service image with a role per container, exposing `/_stats`, `/_chaos` and `/metrics`.
- **The cluster:** `rmq1`..`rmq3`, managed through the `cluster` scenario service (the controller), which exposes the same `/_stats` and `/_chaos` interface for node-level faults.
- **Background traffic:** `orders` publishes 40 msg/s by default (persistent, with confirms); lessons and incidents change the rate.
- **Reset:** `POST /_chaos {"reset": true}` on every service restores consumers, publisher settings, the topology and policy; on `cluster` it starts and reconnects every node and restores watermarks, disk limits and consumer timeouts. The drills engine resets after every experiment and incident, and the lab expires lesson-applied faults after `RABBIT_LAB_FAULT_TTL` (900 s).

## Fault catalogue

Faults are chaos keys posted to a scenario service (`POST /api/scenario/services/<id>/chaos`); `{"reset": true}` on every service (and the cluster) removes them all.

| Fault | Keys | Service | Removed by | Time limit | Evidence |
|---|---|---|---|---|---|
| poison loop | `poison_every: N`, `on_error: requeue` | a consumer (billing, shipping, email) | reset | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_channel_messages_redelivered_total` |
| slow consumer | `slow_ms`, `ack_delay_ms`, `prefetch`, `workers`, `stopped` | a consumer | reset | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_detailed_queue_messages_ready` rising |
| hoarding worker | `hoarder: true` (worker 0: prefetch 0, slow) | a consumer | reset | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_detailed_queue_messages_unacked` |
| routing change | `routing_key: "order.created.v2.{region}"` (email binds `order.created.*`, the others `order.created.#`) | orders | reset | incident or experiment length; lesson faults expire after 900 s | `pipeline_processed_total{role="email"}` |
| rebinding | `binding: <key>` | a consumer | reset (restores its default binding) | incident or experiment length; lesson faults expire after 900 s | bindings |
| connection churn | `connection_per_publish: true`, `node: rmq1` | orders | reset | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_connections_opened_total` by node |
| transient publishes | `transient: true`, `confirms: false` | orders | reset | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_queue_messages_persistent` |
| policy gap | `ha_pattern: <regex>` (re-points `ha-pipeline`) | orders | reset (restores the pattern) | incident or experiment length; lesson faults expire after 900 s | queue `policy`, mirrors |
| publish rate | `/_load {rps}` (max 2000) | orders | reset (40/s) | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_global_messages_received_total` |
| node faults | `node_stop|kill|restart|disconnect|pause|start|connect: rmqN` | cluster (controller) | reset heals: starts, reconnects, unpauses | incident or experiment length; lesson faults expire after 900 s | `up{job="rabbitmq"}`, queue state |
| memory alarm | `memory_watermark: {node, value}` | cluster | reset restores 0.6 | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_alarms_memory_used_watermark` |
| disk alarm | `disk_limit: {node, value}` | cluster | reset restores 1GB | incident or experiment length; lesson faults expire after 900 s | `rabbitmq_alarms_free_disk_space_watermark` |
| consumer timeout | `consumer_timeout_ms` (every node, `application:set_env`) | cluster | reset restores 30 min | incident or experiment length; lesson faults expire after 900 s | channel closes, `pipeline_duplicates_total` |
| temporary policy | `policy: {vhost, name, pattern, definition, priority, apply_to}` | cluster | reset clears it | incident or experiment length; lesson faults expire after 900 s | queue `effective_policy_definition` |
| load generator | `perf_test: {args, seconds}` (PerfTest container on the cluster network) | cluster | reset removes it and its leftover `perf.*` queues | PerfTest `-z seconds` (5 to 900 s), then reset | `rabbitmq_global_messages_received_total` |

## Isolation

- **Per run:** each code run gets its own vhost `run-<id>` and a user that can only reach that vhost; the vhost and user are deleted after the run's checks finish. Console tasks get a workspace vhost per learner and lesson, kept between runs until Reset. Sandboxes are separate containers named after the workspace. Events, stats, drained messages and ledger entries are all keyed by vhost or run id.
- **Shared on purpose:** the order pipeline and the three cluster nodes. Experiments, incidents and destructive console tasks against shared nodes take the single scenario lock, so a team game day runs one incident on one cluster, and `RABBIT_LAB_SCENARIO_CONTROL=admins` limits who may start them.

## Spike

Command:

```text
venv/bin/python spike.py      # per-run vhost + user, events, stats, metric labels
venv/bin/python spike2.py     # per-queue consumer-timeout policy with channel_tick_interval = 2000
```

Output:

```text
create vhost 201
create user 201
perms 201
channel error: (406, "PRECONDITION_FAILED - inequivalent arg 'x-max-length' for queue 'billing' in vhost 'run-spike1': received the value '3' of type 'signedint' but current is none")
events:
  connection.created {'name': '172.18.0.1:60152 -> 172.18.0.3:5672', 'user': 'run-spike1', 'vhost': 'run-spike1'}
  channel.created {'name': '172.18.0.1:60152 -> 172.18.0.3:5672 (1)', 'number': 1, 'user': 'run-spike1', 'vhost': 'run-spike1'}
  exchange.created {'name': 'orders', 'vhost': 'run-spike1'}
  queue.created {'name': 'billing', 'vhost': 'run-spike1'}
  binding.created {'destination_name': 'billing', 'routing_key': 'order.#', 'source_name': 'orders', 'vhost': 'run-spike1'}
  consumer.created {'consumer_tag': 'ctag1.7acb74dea1f34c64b692fc9c6e391bcf', 'queue': 'slow', 'vhost': 'run-spike1'}
vhost message_stats: {'publish': 2, 'confirm': 0, 'return_unroutable': 0, 'drop_unroutable': 0, 'deliver': 1, 'redeliver': 0, 'ack': 0, ...}
['rabbitmq_queue_messages_ready{vhost="run-spike1",queue="slow"} 0', 'rabbitmq_queue_messages_ready{vhost="run-spike1",queue="billing"} 1']
consumer-timeout policy, default channel tick: delivered 1 after 8.0 s -> None   (not enforced yet: checked on the 60 s channel tick)
consumer-timeout policy, channel_tick_interval 2000: delivered [False] after 4.0 s -> (406, 'PRECONDITION_FAILED - delivery acknowledgement on channel 1 timed out. Timeout value used: 3000 ms. ...')
```

Consequences for phase 4: the lab cluster sets `collect_statistics_interval = 1000` and, in `advanced.config`, `channel_tick_interval = 2000`, so counters and consumer timeouts show up within a run. Lessons that touch either say the lab differs from the 5 s and 60 s defaults.
