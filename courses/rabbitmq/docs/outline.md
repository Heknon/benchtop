# Course outline: RabbitMQ 3.13 with classic queues, operated on VMs

Built from `course/concept-map.md`. Every lesson runs against the lab's real
3-node RabbitMQ 3.13.7 cluster (or a sandbox node or cluster the lab starts for
the lesson), and every check reads what the broker actually did.

## Tracks

| Track id | Title | For whom | Requires |
|---|---|---|---|
| amqp | AMQP from zero | anyone who has used `ack` and `nack` but not designed a topology | none |
| reliability | Not losing messages | anyone who writes publishers or consumers, or reviews them | none |
| classic-queues | Classic queues and mirroring | people running 3.x classic queues in production | none |
| operations | Running the cluster on VMs | the people on call for the cluster | sandbox nodes (lab-managed) |
| observing | Observing RabbitMQ | anyone who builds dashboards or alerts for the cluster | victoriametrics |
| scale | Throughput and capacity | people sizing or tuning a cluster at tens of thousands of msg/s | perf-test image |
| incidents | Incidents | everyone on the rotation; the capstone | victoriametrics |

## Lessons

### Module: amqp/model: Exchanges, bindings and queues

- **Assumes:** Python basics
- **Skip if:** you can explain why a publisher never names a queue, and pick an exchange type for a new event

Stage is one of `happy` (use it correctly), `options` (the settings people
use), `failure` (something breaks; fix or diagnose it), `judgment` (when to use
it, when not, what it costs) and `capstone` (incidents). Order lessons by stage.

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| amqp/first-message | Your first message | code | happy | 6 | amqp-model, default-exchange, connections-channels | nothing | `target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_direct.beam`, `api:/api/queues/{vhost}` | a publisher and a consumer in Python | the queue exists in the run's vhost; the verifier counts every message published and consumed |
| amqp/exchanges-and-bindings | Exchanges and bindings | code | happy | 8 | exchange-types, bindings | Your first message | `target/plugins/rabbit-3.13.7/ebin/rabbit_binding.beam`, `api:/api/bindings/{vhost}` | a direct exchange, two queues and their bindings | bindings exist; each queue holds exactly the messages routed to it |
| amqp/topic-routing | Topic routing with wildcards | code | options | 8 | topic-routing, bindings | Exchanges and bindings | `target/plugins/rabbit-3.13.7/ebin/rabbit_db_topic_exchange.beam` | topic bindings with `*` and `#` | each queue receives exactly the routing keys it should, none extra |
| amqp/fanout-and-headers | Fanout and headers exchanges | code | options | 6 | exchange-types | Exchanges and bindings | `target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_headers.beam` | a fanout exchange and a headers binding with `x-match` | per-queue message sets match the expected routing |
| amqp/message-properties | Message properties and headers | code | options | 5 | message-properties | Your first message | `target/plugins/rabbit-3.13.7/ebin/mc_amqpl.beam` | messages with `message_id`, `content_type`, `timestamp` and headers | the verifier reads each message's properties from the queue |
| amqp/connections-and-channels | One connection, many channels | code | failure | 8 | connections-channels, channel-leaks | Your first message | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#channel_max`, `metric:rabbitmq_connections_opened_total` | a publisher that reuses one connection | connections opened by the run ≤ 1 (management API per-vhost connections); every message delivered |
| amqp/permissions | Vhosts and permissions | task | failure | 6 | vhosts-permissions | Your first message | `cmd:rabbitmqctl set_permissions`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#default_vhost` | permission regexes for an app user | the app user can publish to `orders` and cannot declare queues (the lab tries both) |
| amqp/choosing-exchanges | Choosing an exchange type | quiz | judgment | 5 | exchange-types, topic-routing, default-exchange | Exchanges and bindings | `target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_topic.beam` | answers | answer key |

### Module: amqp/consuming: Acks, prefetch and redelivery

- **Assumes:** the AMQP model
- **Skip if:** you know what happens to unacked messages when a consumer dies, and how to set prefetch

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| amqp/nack-and-requeue | Nack, reject and requeue | code | options | 7 | nack-requeue | Manual acks survive a crash | `metric:rabbitmq_global_messages_dead_lettered_rejected_total` | a consumer that rejects invalid messages and requeues transient failures | invalid messages are not redelivered; valid ones are processed exactly once |
| amqp/manual-acks | Manual acks survive a crash | code | failure | 7 | manual-acks, redelivery | Your first message | `metric:rabbitmq_global_messages_delivered_consume_auto_ack_total`, `course/evidence/amqp_basics.py` | a consumer that acks after processing | the run's consumer crashes once by design; the verifier finds every message processed or still queued |
| amqp/prefetch | Prefetch and fair dispatch | code | failure | 8 | prefetch, consumer-utilisation | Manual acks survive a crash | `metric:rabbitmq_channel_prefetch`, `course/evidence/amqp_basics.py` | two consumers, one slow, with a prefetch that shares work | max unacked per consumer ≤ the prefetch; the fast consumer processes most messages; the run finishes within the time limit |
| amqp/redelivery | What redelivered tells you | quiz | failure | 5 | redelivery, at-least-once, basic-get | Manual acks survive a crash | `metric:rabbitmq_global_messages_redelivered_total`, `metric:rabbitmq_global_messages_get_empty_total` | answers | answer key |

### Module: amqp/publishing: Publishing safely

- **Assumes:** the AMQP model
- **Skip if:** your publishers use confirms, persistent messages and `mandatory`, and handle channel errors

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| amqp/publisher-confirms | Publisher confirms | code | happy | 8 | publisher-confirms | Your first message | `metric:rabbitmq_global_messages_confirmed_total`, `course/evidence/node_failure.plain.out` | a publisher that waits for confirms and reports nacks | the queue rejects some publishes by design; the learner's reported nacks match the broker's, and the rest are in the queue |
| amqp/persistence | Durable queues and persistent messages | code | failure | 8 | persistence, queue-flags | Your first message | `course/evidence/node_failure.plain.out`, `metric:rabbitmq_queue_messages_persistent` | a durable queue and persistent publishes | queue is durable; `messages_persistent` equals messages published (management API) |
| amqp/unroutable | Messages that go nowhere | code | failure | 8 | unroutable, alternate-exchange, bindings | Exchanges and bindings | `metric:rabbitmq_global_messages_unroutable_dropped_total`, `key:alternate-exchange` | `mandatory` publishes with a return handler, or an alternate exchange with a bound queue | zero messages dropped as unroutable in the run's vhost; misrouted messages are in the alternate queue or reported |
| amqp/declare-and-channel-errors | Declares, arguments and channel errors | code | failure | 8 | declare-equivalence, channel-errors | Your first message | `course/evidence/amqp_basics.py` | a publisher that survives an existing queue with other arguments and a channel error | exit code 0; every message delivered after the error; no `406` on the final declare |

### Module: reliability/dead-letters: Dead letters, TTLs and limits

- **Assumes:** manual acks, publisher confirms
- **Skip if:** you have configured a DLX, TTLs and length limits, and know which overflow mode drops data

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| reliability/dead-letter-exchange | Dead-letter exchanges | code | happy | 7 | dead-lettering | Nack, reject and requeue | `metric:rabbitmq_global_messages_dead_lettered_rejected_total`, `key:x-dead-letter-exchange` | a queue with a DLX and a bound dead-letter queue | rejected messages arrive in the DLQ with `x-death` reason `rejected` |
| reliability/ttl | Message TTL and expiry | code | options | 7 | ttl-expiry, dead-lettering | Dead-letter exchanges | `key:x-message-ttl`, `key:x-expires`, `metric:rabbitmq_global_messages_dead_lettered_expired_total` | queue TTL, per-message expiration and an expiring queue | expired messages dead-letter with reason `expired` within the expected window; the idle queue is deleted |
| reliability/max-length | Length limits and overflow | code | failure | 8 | max-length | Publisher confirms | `metric:rabbitmq_global_messages_dead_lettered_maxlen_total`, `course/evidence/amqp_basics.py` | a bounded queue whose publisher handles overflow without losing data | the verifier's sequence numbers show no message lost; nacks handled and retried |
| reliability/policies-vs-arguments | Policies instead of arguments | task | failure | 8 | policies | Dead-letter exchanges | `cmd:rabbitmqctl set_policy`, `api:/api/policies/{vhost}` | a policy that sets the DLX and length limit on matching queues | queues have the policy's settings in `effective_policy_definition` and no `x-` arguments; a second, conflicting policy no longer wins |

### Module: reliability/failures: When processing fails

- **Assumes:** dead-letter exchanges
- **Skip if:** your consumers cap retries, park poison messages, dedupe, and reconnect on their own

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| reliability/poison-messages | Poison messages | code | failure | 10 | poison-messages, nack-requeue, dead-lettering | Nack, reject and requeue | `metric:rabbitmq_global_messages_redelivered_total`, `course/evidence/amqp_basics.py` | a consumer that gives up on a message after N attempts and parks it | redeliveries in the run ≤ a small bound; the poison message is in the parking queue; every other message processed |
| reliability/delayed-retries | Delayed retries | code | failure | 10 | retry-patterns, ttl-expiry | Dead-letter exchanges | `key:x-dead-letter-routing-key`, `metric:rabbitmq_global_messages_dead_lettered_expired_total` | a retry queue with a TTL that dead-letters back, capped at 3 attempts | transient failures succeed on retry after at least the delay; permanent failures parked after 3 attempts |
| reliability/idempotent-consumers | Idempotent consumers | code | failure | 10 | at-least-once, redelivery | Manual acks survive a crash | `metric:rabbitmq_global_messages_redelivered_total` | a consumer that applies each `message_id` once | the lab redelivers part of the batch; the side-effect log has each id exactly once |
| reliability/consumer-timeout | Slow handlers and the consumer timeout | code | failure | 8 | consumer-timeout | Manual acks survive a crash | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#consumer_timeout` | a consumer whose slow handler no longer exceeds the timeout (lowered for the run) | no channel closed with `PRECONDITION_FAILED`; each message processed once |
| reliability/client-recovery | Reconnecting after failure | code | failure | 12 | client-recovery, heartbeats | Manual acks survive a crash | `api:/api/connections/{name}`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#heartbeat` | a consumer that reconnects, redeclares and resumes | the lab closes the learner's connection mid-run; a consumer is back within 10 s; every message processed |
| reliability/single-active-consumer | Ordered processing | code | failure | 7 | single-active-consumer | Prefetch and fair dispatch | `key:x-single-active-consumer` | two consumers that never process out of order | per-key sequence in the side-effect log is strictly increasing |
| reliability/guarantees | Guarantees end to end | quiz | judgment | 6 | at-least-once, publisher-confirms, manual-acks, persistence | Publisher confirms | `course/evidence/node_failure.plain.out` | answers | answer key |

### Module: classic-queues/internals: How a classic queue works

- **Assumes:** the AMQP model
- **Skip if:** you know where a classic queue's messages live, when they page to disk, and why one queue can't use more than one core

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| classic-queues/home-node | A queue lives on one node | experiment | failure | 10 | cq-home-node, cluster-metadata | nothing | `course/evidence/node_failure.plain.out`, `target/plugins/rabbit-3.13.7/ebin/rabbit_amqqueue_process.beam` | answers after the experiment | outcome from the experiment engine; answer key |
| classic-queues/storage-and-paging | Storage versions and paging | task | failure | 10 | cq-storage-version, lazy-queues, msg-store-index | nothing | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#classic_queue.default_version`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_index_embed_msgs_below`, `metric:rabbitmq_queue_messages_paged_out` | three queues (v1, v2, lazy) filled by the lab, then answers read from their stats | queue `storage_version` and arguments; answers compared with live memory and paging numbers |
| classic-queues/one-queue-one-core | One queue, one core | experiment | failure | 10 | queue-process, sharding | nothing | `metric:rabbitmq_queue_process_reductions_total`, `cmd:docker run pivotalrabbitmq/perf-test` | answers after the experiment | PerfTest rate for 1 queue vs 4; answer key |
| classic-queues/sharding | Spreading load with a consistent hash exchange | code | failure | 8 | sharding | Exchanges and bindings | `target/plugins/rabbitmq_consistent_hash_exchange-3.13.7/ebin/rabbit_exchange_type_consistent_hash.beam` | a consistent hash exchange over 4 queues | every key lands in one queue only; queue sizes within ±30% of each other |
| classic-queues/long-queues | Why queues should be short | query | failure | 8 | long-queues, lazy-queues | nothing | `metric:rabbitmq_queue_messages_paged_out`, `metric:rabbitmq_queue_disk_reads_total` | a MetricsQL query | result matches a reference query at the same instant |

### Module: classic-queues/mirroring: Mirrored queues (3.x HA)

- **Assumes:** a queue lives on one node
- **Skip if:** you know what `ha-sync-mode` and `ha-promote-on-shutdown` do, and have watched a promotion

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| classic-queues/mirroring-policy | Mirroring with a policy | task | happy | 8 | ha-policies, policies | A queue lives on one node | `cmd:rabbitmqctl set_policy ha-two "^mq\." '{"ha-mode":"exactly","ha-params":2}'`, `course/evidence/node_failure.mirror.out` | an `ha-mode` policy for the order queues | every `orders.*` queue has one synchronised mirror; unrelated queues are untouched |
| classic-queues/failover | Losing the leader | experiment | happy | 10 | ha-policies, mirror-promotion | Mirroring with a policy | `course/evidence/node_failure.mirror.out` | answers after the experiment | outcome; answer key (messages kept, new leader, new mirror) |
| classic-queues/mirror-sync | Unsynchronised mirrors | task | failure | 10 | mirror-sync | Mirroring with a policy | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#mirroring_sync_batch_size`, `cmd:rabbitmqctl sync_queue` | find the queues with unsynchronised mirrors and synchronise them | every mirrored queue reports all mirrors in `synchronised_slave_nodes` |
| classic-queues/promotion | When the queue refuses to fail over | experiment | failure | 12 | mirror-promotion, maintenance-mode | Unsynchronised mirrors | `course/evidence/unsynced_promotion.py`, `key:ha-promote-on-shutdown` | answers after the experiment | outcome (queue availability probe); answer key |
| classic-queues/leader-placement | Where leaders live | task | failure | 8 | leader-placement, connection-placement | Mirroring with a policy | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator`, `cmd:rabbitmq-queues rebalance` | leaders spread over the three nodes | no node leads more than half of the `orders.*` queues |
| classic-queues/mirroring-cost | What mirroring costs | experiment | failure | 8 | mirroring-cost | Mirroring with a policy | `target/plugins/rabbit-3.13.7/ebin/gm.beam`, `cmd:docker run pivotalrabbitmq/perf-test` | answers after the experiment | PerfTest rates for no mirroring, `exactly 2` and `all`; answer key |

### Module: operations/cluster: The cluster

- **Assumes:** a queue lives on one node
- **Skip if:** you have joined a node to a cluster, handled a partition, and chosen health checks for a load balancer

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| operations/cluster-formation | Joining and leaving a cluster | task | happy | 10 | clustering | nothing | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#cluster_formation.classic_config.nodes.$node`, `target/sbin/rabbitmqctl` | CLI commands that join a spare node, then remove it | `cluster_status` lists the spare node, then no longer does |
| operations/cli-inspection | Finding things with the CLI | task | happy | 6 | cli-inspection | nothing | `target/sbin/rabbitmqctl`, `cmd:rabbitmqctl list_consumers` | answers found with `rabbitmqctl` | answers compared with live broker state |
| operations/what-is-replicated | What the cluster shares | quiz | options | 5 | cluster-metadata | A queue lives on one node | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#mnesia_table_loading_retry_timeout` | answers | answer key |
| operations/node-wont-join | A node that won't join | task | failure | 8 | clustering | Joining and leaving a cluster | `deploy/cluster/compose.yaml`, `cmd:rabbitmqctl join_cluster` | a fix for a sandbox node that fails to join (wrong cookie) | `cluster_status` on the cluster lists the node as running |
| operations/partitions | Network partitions | experiment | failure | 12 | partitions, net-ticktime | Joining and leaving a cluster | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#cluster_partition_handling`, `course/evidence/partition.out` | answers after the experiment | outcome; time to pause compared with the recorded disconnect; answer key |
| operations/health-checks | Health checks that tell the truth | task | failure | 8 | health-checks | Network partitions | `target/sbin/rabbitmq-diagnostics`, `cmd:rabbitmq-diagnostics check_local_alarms` | a health-check command list | the lab runs it against a healthy node, an alarmed node and a paused node; it passes only on the healthy one |

### Module: operations/resources: Memory, disk and file descriptors

- **Assumes:** publishing safely
- **Skip if:** you know how a node computes its memory limit and what happens to publishers when an alarm fires

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| operations/memory-watermark | How much memory does the node think it has? | config | failure | 10 | memory-watermark, capacity-planning | nothing | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#total_memory_available_override_value`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative` | a `rabbitmq.conf` for a sandbox node with 1 GB | the sandbox node's `rabbitmq_resident_memory_limit_bytes` is within 5% of the intended limit |
| operations/memory-alarm | One node's alarm stops everyone | experiment | failure | 10 | connection-blocked, credit-flow | Publisher confirms | `metric:rabbitmq_alarms_memory_used_watermark`, `course/evidence/alarms_and_defaults.py` | answers after the experiment | outcome; connection states recorded during the fault; answer key |
| operations/memory-breakdown | Where the memory went | task | failure | 8 | memory-breakdown, management-stats | How much memory does the node think it has? | `cmd:rabbitmq-diagnostics memory_breakdown`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_calculation_strategy` | the cause of a sandbox node's memory alarm with near-empty queues, found with `memory_breakdown`, and the fix | the alarm clears; answers compared with the node's live breakdown |
| operations/disk-alarm | The disk alarm | experiment | failure | 8 | disk-alarm, connection-blocked | One node's alarm stops everyone | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#disk_free_limit.absolute`, `metric:rabbitmq_alarms_free_disk_space_watermark` | answers after the experiment | outcome; answer key |
| operations/file-descriptors | Running out of file descriptors | task | failure | 7 | file-descriptors | nothing | `metric:rabbitmq_process_max_fds`, `metric:rabbitmq_alarms_file_descriptor_limit` | a fix for a sandbox node started with a low `ulimit -n` | the sandbox node accepts 500 connections; `rabbitmq_process_max_fds` above the target |
| operations/heartbeats | Heartbeats and blocked clients | code | failure | 8 | heartbeats | Manual acks survive a crash | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#heartbeat` | a consumer whose long handler no longer starves heartbeats | the connection is never closed for a missed heartbeat; every message processed |

### Module: operations/maintenance: Maintenance and upgrades

- **Assumes:** mirrored queues, the cluster
- **Skip if:** you have done a rolling restart and a minor upgrade without dropping a queue

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| operations/feature-flags | Feature flags | task | options | 8 | feature-flags | nothing | `cmd:rabbitmqctl list_feature_flags`, `target/plugins/rabbit-3.13.7/ebin/rabbit_feature_flags.beam` | flags enabled on a sandbox cluster | `list_feature_flags` reports every stable flag enabled |
| operations/definitions | Backing up the topology | task | failure | 8 | definitions | nothing | `cmd:rabbitmqctl export_definitions`, `target/plugins/rabbit-3.13.7/ebin/rabbit_definitions.beam` | an export, then a restore into a wiped vhost | exchanges, queues, bindings and policies match the original |
| operations/drain-and-restart | A safe rolling restart | task | failure | 12 | maintenance-mode, rolling-restart | When the queue refuses to fail over | `target/sbin/rabbitmq-upgrade`, `cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` | CLI commands that restart `rmq2` safely | the lab's availability probe saw no queue unavailable; every mirror synchronised at the end |
| operations/rolling-upgrade | A minor upgrade, one node at a time | task | failure | 15 | upgrade-path, feature-flags, rolling-restart | A safe rolling restart | `target/sbin/rabbitmq-upgrade`, `cmd:rabbitmq-diagnostics check_if_any_deprecated_features_are_used` | a 3.12 sandbox cluster upgraded to 3.13 | every node on 3.13.7; flags enabled; the verifier lost no messages during the upgrade |
| operations/whats-different-in-4 | What changes in 4.x | task | failure | 10 | v4-changes, quorum-queues | Mirroring with a policy | `course/evidence/amqp_basics.py`, `target/plugins/rabbit-3.13.7/ebin/rabbit_quorum_queue.beam` | 3.13 definitions with `ha-mode` policies imported into a 4.1 sandbox, then fixed with quorum queues and a delivery limit | the import's rejected policies are replaced; queues are `quorum`; the poison message is dead-lettered after the limit |
| operations/migrating-to-quorum | Moving a queue to a 4.x cluster | task | failure | 12 | quorum-queues, shovel | What changes in 4.x | `target/plugins/rabbitmq_shovel-3.13.7/ebin/rabbit_shovel_worker.beam`, `target/plugins/rabbitmq_federation-3.13.7/ebin/rabbit_federation_app.beam` | a shovel from a 3.13 classic queue to a 4.1 quorum queue, fixed so a link restart loses nothing | the lab restarts the shovel mid-transfer; every message arrives at least once and none is lost |

### Module: observing/metrics: The metrics that matter

- **Assumes:** MetricsQL basics (a refresher is in the first lesson)
- **Skip if:** you can write the queries for publish, deliver and redelivery rates, memory headroom and backlog growth

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| observing/prometheus-endpoints | Aggregated and per-object metrics | query | happy | 8 | prometheus-endpoints, key-metrics | nothing | `target/plugins/rabbitmq_prometheus-3.13.7/priv/schema/rabbitmq_prometheus.schema#prometheus.return_per_object_metrics`, `course/evidence/prometheus-metrics-3.13.txt` | a query for the cluster's publish rate | result matches the reference at the same instant |
| observing/dashboard | A cluster dashboard | task | happy | 10 | broker-red-use, key-metrics | Publish, deliver, ack and redeliver | `metric:rabbitmq_global_messages_delivered_total` | a Grafana dashboard | the dashboard has panels for publish, deliver, redelivery, backlog and memory headroom (Grafana API) |
| observing/message-rates | Publish, deliver, ack and redeliver | query | options | 8 | key-metrics, broker-red-use | Aggregated and per-object metrics | `metric:rabbitmq_global_messages_received_total`, `metric:rabbitmq_global_messages_redelivered_total` | a query for the redelivery ratio | result matches the reference |
| observing/queue-health | Queues that are falling behind | query | options | 8 | consumer-utilisation, long-queues | Aggregated and per-object metrics | `metric:rabbitmq_queue_consumer_utilisation`, `metric:rabbitmq_queue_messages_ready` | a query listing queues whose backlog grows | result matches the reference |
| observing/node-health | Memory and descriptor headroom | query | options | 8 | broker-red-use, memory-watermark, file-descriptors | Aggregated and per-object metrics | `metric:rabbitmq_process_resident_memory_bytes`, `metric:rabbitmq_resident_memory_limit_bytes` | a query for memory headroom per node | result matches the reference |
| observing/logs | Reading node logs | quiz | options | 5 | logs, partitions | nothing | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#log.dir`, `course/evidence/partition.out` | answers about real log excerpts | answer key |
| observing/silent-drops | Finding messages that vanish | query | failure | 8 | unroutable, key-metrics | Messages that go nowhere | `metric:rabbitmq_global_messages_unroutable_dropped_total` | a query that shows which node drops messages | result matches the reference while the scenario drops messages |
| observing/scrape-cost | When scraping hurts | experiment | failure | 8 | prometheus-endpoints, management-stats | Aggregated and per-object metrics | `target/plugins/rabbitmq_prometheus-3.13.7/priv/schema/rabbitmq_prometheus.schema#prometheus.return_per_object_metrics`, `target/plugins/rabbitmq_prometheus-3.13.7/priv/schema/rabbitmq_prometheus.schema#prometheus.filter_aggregated_queue_metrics_pattern` | answers after the experiment | scrape duration and size for `/metrics` vs `/metrics/per-object` with 20,000 queues; answer key |
| observing/management-stats | The cost of statistics | quiz | judgment | 6 | management-stats, prometheus-endpoints | Aggregated and per-object metrics | `target/plugins/rabbitmq_management-3.13.7/priv/schema/rabbitmq_management.schema#management.rates_mode`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#collect_statistics_interval` | answers | answer key |
| observing/alerts | Alerts worth waking up for | task | judgment | 10 | key-metrics, connection-blocked, poison-messages | A cluster dashboard | `metric:rabbitmq_alarms_memory_used_watermark`, `metric:rabbitmq_global_messages_unroutable_dropped_total` | Grafana alert rules | rules exist for alarms, unroutable drops, redelivery storms and queues with messages and no consumers (Grafana API) |

### Module: scale/throughput: Throughput

- **Assumes:** publisher confirms, prefetch
- **Skip if:** you have benchmarked a cluster with PerfTest and tuned confirms, prefetch and acks for throughput

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| scale/perf-test | Benchmarking with PerfTest | task | happy | 10 | perf-test | nothing | `cmd:docker run pivotalrabbitmq/perf-test` | a PerfTest run with chosen producers, consumers and message size | the run happened with those parameters; the reported rate is within 10% of the broker's own count |
| scale/confirm-windows | Confirms without the wait | code | failure | 10 | confirm-throughput, publisher-confirms | Publisher confirms | `metric:rabbitmq_channel_messages_unconfirmed`, `metric:rabbitmq_global_messages_confirmed_total` | a publisher with a window of outstanding confirms | rate above the target; every message confirmed; nacks retried |
| scale/prefetch-and-acks | Prefetch and acks for throughput | code | failure | 10 | throughput-tuning, prefetch | Prefetch and fair dispatch | `metric:rabbitmq_channel_messages_acked_total`, `metric:rabbitmq_queue_consumer_capacity` | a consumer tuned with prefetch and `multiple` acks | consume rate above the target; unacked never above the prefetch |
| scale/credit-flow | Flow control | experiment | failure | 8 | credit-flow | Benchmarking with PerfTest | `target/plugins/rabbit_common-3.13.7/ebin/credit_flow.beam`, `cmd:rabbitmqctl list_connections name state` | answers after the experiment | outcome; connection states recorded; answer key |
| scale/message-size | Message size | experiment | failure | 8 | message-size | Benchmarking with PerfTest | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#max_message_size`, `metric:rabbitmq_queue_messages_bytes` | answers after the experiment | PerfTest rates and memory at 1 KB vs 100 KB; answer key |

### Module: scale/connections: Connections and channels at scale

- **Assumes:** one connection, many channels
- **Skip if:** your services keep long-lived connections, close their channels, and spread over the nodes

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| scale/connection-churn | Connection churn | code | failure | 8 | connection-churn | One connection, many channels | `metric:rabbitmq_connections_opened_total` | a publisher that stops opening a connection per message | connections opened by the run ≤ 2; rate above the target |
| scale/channel-leaks | Channel leaks | code | failure | 7 | channel-leaks | One connection, many channels | `metric:rabbitmq_channels`, `metric:rabbitmq_connection_channels` | a request handler that reuses or closes its channels | channels open at the end of the run ≤ 2 |
| scale/spreading-connections | Spreading connections over the nodes | quiz | judgment | 6 | connection-placement, leader-placement | Where leaders live | `metric:rabbitmq_connections`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator` | answers | answer key |

### Module: scale/capacity: Capacity

- **Assumes:** throughput, memory watermark
- **Skip if:** you have sized a cluster for a consumer outage

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| scale/capacity-plan | Sizing for an outage | quiz | judgment | 12 | capacity-planning, long-queues | How much memory does the node think it has? | `metric:rabbitmq_queue_messages_bytes`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative` | numeric answers for backlog size and headroom at 50k msg/s | answers within tolerance of the computed values |
| scale/backlog-headroom | Will the cluster survive a consumer outage? | experiment | judgment | 10 | capacity-planning, long-queues | Sizing for an outage | `metric:rabbitmq_alarms_memory_used_watermark`, `metric:rabbitmq_queue_messages_paged_out` | answers after the experiment | outcome (memory headroom stays above the limit); answer key |

### Module: incidents/capstone: Incidents

- **Assumes:** the metrics that matter, and the tracks matching each incident
- **Skip if:** never; these are the point of the course

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| incidents/poison-pill | Billing is busy and nothing moves | incident | capstone | 15 | poison-messages, key-metrics | Publish, deliver, ack and redeliver | `metric:rabbitmq_global_messages_redelivered_total` | answers and a query | fault start, cause and mechanism against the recorded fault; evidence query against live data |
| incidents/publishers-hang | The orders API hangs, consumers are fine | incident | capstone | 15 | connection-blocked, memory-watermark, long-queues | One node's alarm stops everyone | `metric:rabbitmq_alarms_memory_used_watermark` | answers and a query | same |
| incidents/missing-emails | No emails since the deploy | incident | capstone | 12 | unroutable, bindings, topic-routing | Finding messages that vanish | `metric:rabbitmq_global_messages_unroutable_dropped_total` | answers and a query | same |
| incidents/backlog-wont-drain | We doubled the workers and the backlog didn't move | incident | capstone | 15 | prefetch, consumer-utilisation | Prefetch and fair dispatch | `metric:rabbitmq_queue_messages_unacked`, `metric:rabbitmq_queue_consumer_utilisation` | answers and a query | same |
| incidents/hot-node | One node at 100% CPU | incident | capstone | 15 | connection-churn, connection-placement, broker-red-use | Connection churn | `metric:rabbitmq_connections_opened_total` | answers and a query | same |
| incidents/lost-after-patch | Orders missing after patching a node | incident | capstone | 15 | persistence, cq-home-node, ha-policies, rolling-restart | Durable queues and persistent messages | `metric:rabbitmq_queue_messages_persistent`, `course/evidence/node_failure.plain.out` | answers and a query | same |
| incidents/periodic-reconnects | Workers reconnect every few minutes | incident | capstone | 12 | consumer-timeout, heartbeats, at-least-once | Slow handlers and the consumer timeout | `metric:rabbitmq_channels_closed_total`, `metric:rabbitmq_global_messages_redelivered_total` | answers and a query | same |
| incidents/minute-of-not-found | A minute of "queue not found" | incident | capstone | 15 | partitions, cq-home-node, net-ticktime | Network partitions | `course/evidence/partition.out`, `metric:rabbitmq_queues` | answers and a query | same |

## Capstone incidents

| id | Symptom brief | Hidden fault | Fault | Misleading symptom | Signals | When / where / what | Evidence |
|---|---|---|---|---|---|---|---|
| incidents/poison-pill | "#billing-oncall: billing workers are at 100% CPU but the queue isn't going down. Did RabbitMQ stop delivering?" | billing consumers requeue one malformed message forever; it starves real work | `poison loop` | the workers look healthy and busy; queue depth is flat, not growing, so it reads as "slow" | `metric:rabbitmq_global_messages_redelivered_total`, `metric:rabbitmq_global_messages_acknowledged_total` | start: first poison publish; where: the `billing` consumers; what: requeue loop with no attempt limit | `sum(rate(rabbitmq_global_messages_redelivered_total[1m])) / sum(rate(rabbitmq_global_messages_delivered_total[1m]))` near 1 |
| incidents/publishers-hang | "#orders-api: checkout requests time out. RabbitMQ's consumers are all fine, the queues are draining. Is it our API?" | shipping consumers slowed by their downstream; the backlog on `rmq3` drives it into a memory alarm, which blocks every publisher in the cluster | `slow consumer`, `memory alarm` | the API team sees timeouts in their own service; consumers keep draining normally | `metric:rabbitmq_alarms_memory_used_watermark`, `metric:rabbitmq_queue_messages_ready` | start: alarm raised; where: `rmq3`, fed by the shipping backlog; what: memory alarm blocks all publishers | `max by (instance) (rabbitmq_alarms_memory_used_watermark)` |
| incidents/missing-emails | "#notifications: no order emails since the 14:00 deploy. The email worker is up and logs nothing." | the deploy changed the routing key to `order.created.v2`; the `email` binding no longer matches and messages are dropped as unroutable | `routing change` | the email worker is idle and looks broken | `metric:rabbitmq_global_messages_unroutable_dropped_total` | start: deploy time; where: the publisher's routing key vs the `email` binding; what: unroutable drop | `sum(rate(rabbitmq_global_messages_unroutable_dropped_total[1m]))` > 0 |
| incidents/backlog-wont-drain | "#shipping: backlog keeps growing. We doubled the workers an hour ago, nothing changed." | one old worker version runs with prefetch 0 and hoards the backlog as unacked; the new workers sit idle | `hoarding worker`, `slow consumer` | the backlog suggests too few workers | `metric:rabbitmq_queue_messages_unacked`, `metric:rabbitmq_queue_consumer_utilisation` | start: old worker connects; where: one `shipping` consumer; what: unlimited prefetch | `max by (queue) (rabbitmq_queue_messages_unacked)` far above any sane prefetch |
| incidents/hot-node | "#infra: rmq1 is pegged at 100% CPU, rmq2 and rmq3 are idle. Do we need bigger VMs?" | a new reporting job opens a connection per message, all through `rmq1` | `connection churn` | CPU suggests queue load; message rates are normal | `metric:rabbitmq_connections_opened_total`, `metric:rabbitmq_process_open_fds` | start: job started; where: connections to `rmq1`; what: connection churn | `sum by (instance) (rate(rabbitmq_connections_opened_total[1m]))` |
| incidents/lost-after-patch | "#orders: after last night's patching of rmq2, finance says ~2% of orders never reached billing." | the `billing` queue sits on `rmq2`, matches no `ha-mode` policy, and its publisher sends transient messages; the restart drops them | `node faults`, `transient publishes`, `policy gap` | the patch itself looked clean; every node came back healthy | `metric:rabbitmq_queue_messages_persistent`, `metric:rabbitmq_queue_messages` | start: node restart; where: `billing` queue on `rmq2`; what: unmirrored queue plus transient messages | `rabbitmq_queue_messages_persistent{queue="billing"} / rabbitmq_queue_messages{queue="billing"}` = 0 |
| incidents/periodic-reconnects | "#billing: workers log 'channel closed' every few minutes, and some invoices are sent twice." | a slow handler exceeds the (lowered) consumer timeout; the channel is closed and its unacked messages redelivered | `consumer timeout`, `slow consumer` | duplicates look like a publisher bug | `metric:rabbitmq_channels_closed_total`, `metric:rabbitmq_global_messages_redelivered_total` | start: timeout lowered; where: the `billing` consumer; what: consumer timeout, redelivery, duplicate side effects | `sum(increase(rabbitmq_channels_closed_total[5m]))` spikes aligned with redelivery spikes |
| incidents/minute-of-not-found | "#platform: for about a minute several services got NOT_FOUND for their queues, then it fixed itself. Nobody deployed." | `rmq3` lost the network; under `pause_minority` it paused; unmirrored queues on it were unreachable until it rejoined | `node faults` | services blame a deploy or DNS; the cluster looks fine afterwards | `metric:rabbitmq_queues`, `up` per node | start: disconnect; where: `rmq3`; what: partition, pause_minority, home-node queues unavailable | `sum by (instance) (up{job="rabbitmq"})` dips for `rmq3` |

## Decisions

- **3.13.7 is the baseline.** The team runs 3.x on VMs with classic queues; the exact minor is unknown. 3.13 is the last 3.x and the only start point for 4.x. The upgrade lesson uses a 3.12 sandbox to practise a minor upgrade, and the 4.x lessons use a 4.1.8 sandbox.
- **Containers stand in for VMs.** Node stop, kill, network disconnect and restricted `ulimit` model VM failures. Lessons say so where the difference matters (memory detection, file descriptors).
- **Python with `pika` for code lessons.** The team's client languages are unknown; the concepts (acks, prefetch, confirms, recovery) are the same in every AMQP 0-9-1 client, and lessons name the equivalent setting in the Java client where it differs.
- **Ops tasks run CLI commands through the lab.** Lessons that need `rabbitmqctl`, `rabbitmq-diagnostics` or `rabbitmq-upgrade` give the learner a console that runs those tools in the right node container. Destructive tasks run on sandbox nodes or take the shared scenario lock, like Signal Lab's experiments, so one learner cannot break another's lesson.
- **Throughput targets are lab-sized.** The lab cannot reach 50k msg/s on one machine; scale lessons grade relative improvements and lab-sized absolute targets, and the capacity lessons do the 50k msg/s arithmetic explicitly.
- **Every "to confirm" failure mode in the concept map is reproduced before its lesson is written** (phase 5), and the lesson is dropped or changed if the broker does not behave that way.
- `federation` moved to the deliberate gaps: the team's cluster is single-site, and the migration lesson uses a shovel.
- `tls`, `streams`, `auth-backends`, `other-protocols`, `transactions`, `firehose-tracing`, `event-exchange`, `priority-queues` and `rpc-reply-to` are deliberate gaps (see the concept map).
