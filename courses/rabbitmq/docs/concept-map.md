# Concept map: RabbitMQ 3.13 with classic queues, operated on VMs

## Subject

- **Target:** RabbitMQ 3.13.7 on Erlang 26.2.5 (`rabbitmq:3.13-management`), extracted to `target/` by `scripts/extract-target.sh`. The lab runs it as a 3-node cluster (`rmq1`..`rmq3` in Benchtop's `compose.yaml`, configured by `deploy/rabbitmq/rabbitmq.conf`) standing in for VMs. RabbitMQ 4.1.8 is used only to show what changes in 4.x.
- **Audience:** an engineer about to lead the team that runs a ~50k msg/s RabbitMQ 3.x cluster with classic queues on VMs. Knows ack and nack, little else about RabbitMQ. Wants to become the team's domain expert: the AMQP model, client behaviour, broker internals, cluster operations, observability, capacity and incident response.
- **Evidence used:** the 3.13.7 config schemas and their comments (`target/plugins/*/priv/schema/*.schema`); the Prometheus metric catalogue scraped from the live cluster (`docs/evidence/prometheus-metrics-3.13.txt`); and behaviour confirmed by scripts run against the live 3-node cluster, kept with their output in `docs/evidence/` (`amqp_basics.py`, `alarms_and_defaults.py`, `node_failure.py`, `unsynced_promotion.py`, `partition.sh`). RabbitMQ is a technology here, not a codebase, so there is no git history to mine; a confusion score of 3 or more cites either a lab result that contradicts a common belief (including one of mine: see `cq-storage-version`) or a warning in the schema.

## Inventory

| Component | Kind | Artifacts |
|---|---|---|
| Broker (rabbit app) | Erlang application | `target/plugins/rabbit-3.13.7/ebin/rabbit_amqqueue_process.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_channel.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_reader.beam` |
| Classic queue storage | Erlang modules | `target/plugins/rabbit-3.13.7/ebin/rabbit_variable_queue.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_msg_store.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_classic_queue_index_v2.beam` |
| Classic queue mirroring | Erlang modules | `target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_master.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_mirror_queue_slave.beam`, `target/plugins/rabbit-3.13.7/ebin/gm.beam` |
| Resource alarms | Erlang modules | `target/plugins/rabbit_common-3.13.7/ebin/vm_memory_monitor.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_disk_monitor.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_alarm.beam` |
| Partition handling | Erlang modules | `target/plugins/rabbit-3.13.7/ebin/rabbit_node_monitor.beam`, `target/plugins/rabbit-3.13.7/ebin/rabbit_autoheal.beam` |
| Main config | rabbitmq.conf (cuttlefish schema) | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema`, `deploy/rabbitmq/rabbitmq.conf` |
| CLI tools | CLI | `target/sbin/rabbitmqctl`, `target/sbin/rabbitmq-diagnostics`, `target/sbin/rabbitmq-upgrade`, `target/sbin/rabbitmq-queues`, `target/sbin/rabbitmq-plugins` |
| Management plugin | HTTP API + UI | `target/plugins/rabbitmq_management-3.13.7/priv/schema/rabbitmq_management.schema` |
| Prometheus plugin | metrics endpoint `:15692` | `target/plugins/rabbitmq_prometheus-3.13.7/priv/schema/rabbitmq_prometheus.schema`, `docs/evidence/prometheus-metrics-3.13.txt` |
| Shovel and federation | plugins | `target/plugins/rabbitmq_shovel-3.13.7/ebin/rabbit_shovel_worker.beam`, `target/plugins/rabbitmq_federation-3.13.7/ebin/rabbit_federation_app.beam` |
| Consistent hash exchange | plugin | `target/plugins/rabbitmq_consistent_hash_exchange-3.13.7/ebin/rabbit_exchange_type_consistent_hash.beam` |
| Lab cluster | Compose | `deploy/rabbitmq/rabbitmq.conf`, `deploy/rabbitmq/enabled_plugins`, `deploy/rabbitmq/advanced.config` |

## Concepts

Shorthand in this table: every `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#key` cites a key in the 3.13.7 broker schema.

| id | Concept | Freq | Blast | Confusion | Priority | Artifacts | Confusion evidence |
|---|---|---|---|---|---|---|---|
| amqp-model | Publishers send to exchanges, never to queues; bindings route to queues; consumers read queues | 5 | 2 | 2 | 9 | `target/plugins/rabbit-3.13.7/ebin/rabbit_router.beam` | |
| connections-channels | A connection is a TCP socket, a channel is a lightweight session inside it; one per thread | 5 | 3 | 3 | 11 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#channel_max` | `channel_max` defaults to "no limit" in the schema, yet the lab negotiated 2047 (`docs/evidence/amqp_basics.py`) |
| exchange-types | direct, fanout, topic and headers exchanges, and when each fits | 5 | 2 | 2 | 9 | `target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_topic.beam` | |
| default-exchange | The nameless direct exchange that routes by queue name | 4 | 2 | 2 | 8 | `target/plugins/rabbit-3.13.7/ebin/rabbit_exchange_type_direct.beam` | |
| bindings | Bindings and routing keys decide which queues get a copy | 5 | 3 | 2 | 10 | `target/plugins/rabbit-3.13.7/ebin/rabbit_binding.beam` | |
| topic-routing | `*` and `#` wildcards in topic bindings | 4 | 3 | 2 | 9 | `target/plugins/rabbit-3.13.7/ebin/rabbit_db_topic_exchange.beam` | |
| unroutable | A message no binding matches is dropped silently unless `mandatory` or an alternate exchange catches it | 3 | 4 | 4 | 11 | `metric:rabbitmq_global_messages_unroutable_dropped_total`, `docs/evidence/amqp_basics.py` | Lab: publishing to a routing key with no binding raised no error and the publisher was none the wiser; only `mandatory=True` produced `312 NO_ROUTE` |
| alternate-exchange | `alternate-exchange` catches what would be dropped | 2 | 3 | 2 | 7 | `key:alternate-exchange` | |
| queue-flags | durable, exclusive and auto-delete queues: what survives a restart or a disconnect | 4 | 4 | 3 | 11 | `docs/evidence/node_failure.plain.out` | Lab: the non-durable queue was gone after its node restarted (`node_failure.plain.out`) |
| persistence | `delivery_mode=2`: a durable queue alone does not make messages survive a restart | 4 | 5 | 4 | 13 | `docs/evidence/node_failure.plain.out` | Lab: 5 persistent and 5 transient messages in a durable queue; after a node restart only the 5 persistent were left |
| declare-equivalence | Declares are idempotent only with identical arguments; a mismatch is `406 PRECONDITION_FAILED` | 4 | 3 | 4 | 11 | `docs/evidence/amqp_basics.py` | Lab: redeclaring with an added `x-max-length` closed the channel with `inequivalent arg` |
| channel-errors | Soft errors close the channel, hard errors close the connection; clients must reopen | 4 | 3 | 4 | 11 | `docs/evidence/amqp_basics.py` | Lab: publishing to a missing exchange closed the channel (`404 NOT_FOUND`); every later call on it failed |
| vhosts-permissions | vhosts isolate names; users get configure/write/read regexes per vhost | 3 | 3 | 2 | 8 | `cmd:rabbitmqctl set_permissions`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#default_vhost` | |
| message-properties | headers, content type, message id, correlation id, timestamp, expiration | 3 | 2 | 2 | 7 | `target/plugins/rabbit-3.13.7/ebin/mc_amqpl.beam` | |
| manual-acks | Manual acks vs auto-ack: auto-ack loses whatever is in flight when a consumer dies | 5 | 5 | 3 | 13 | `metric:rabbitmq_global_messages_delivered_consume_auto_ack_total` | Lab: closing an unacked consumer returned all 10 in-flight messages to the queue (`amqp_basics.py`); with auto-ack they would be gone |
| nack-requeue | `basic.nack` / `basic.reject` with `requeue=true` vs `false`, and `multiple` | 4 | 4 | 3 | 11 | `metric:rabbitmq_global_messages_dead_lettered_rejected_total` | Lab: requeue puts the message back at the head, so it comes straight back (`amqp_basics.py`) |
| prefetch | `basic.qos` prefetch bounds unacked messages per consumer; 0 means unlimited | 5 | 4 | 4 | 13 | `metric:rabbitmq_channel_prefetch`, `docs/evidence/amqp_basics.py` | Lab: with prefetch 0 one consumer took all 49 waiting messages; with prefetch 10 it held exactly 10 and 40 stayed ready |
| redelivery | The `redelivered` flag and what it does and does not prove | 3 | 3 | 3 | 9 | `metric:rabbitmq_global_messages_redelivered_total` | Lab: messages returned after a consumer closed came back with `redelivered=True` (`amqp_basics.py`) |
| poison-messages | A message that always fails, requeued forever: classic queues have no delivery limit | 3 | 5 | 4 | 12 | `metric:rabbitmq_global_messages_redelivered_total`, `docs/evidence/amqp_basics.py` | Lab: one message was delivered 16,700 times in 3 s; `x-delivery-limit` on a classic queue is rejected with `406` |
| consumer-timeout | A delivery unacked for `consumer_timeout` (30 min) closes the channel | 2 | 4 | 3 | 9 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#consumer_timeout` | Lab: `{ok,1800000}` on 3.13.7 (`alarms_and_defaults.py`); the schema calls it "approximate" |
| basic-get | Polling with `basic.get` vs push with `basic.consume`, and why polling costs | 2 | 2 | 2 | 6 | `metric:rabbitmq_global_messages_get_empty_total` | |
| consumer-utilisation | Consumer utilisation: the share of time a queue can push to its consumers | 3 | 3 | 2 | 8 | `metric:rabbitmq_queue_consumer_utilisation` | |
| single-active-consumer | `x-single-active-consumer` and exclusive consumers for ordered processing | 2 | 3 | 2 | 7 | `key:x-single-active-consumer` | |
| at-least-once | Delivery is at least once: consumers must be idempotent | 4 | 5 | 3 | 12 | `metric:rabbitmq_global_messages_redelivered_total` | Lab: redelivery after a consumer drop repeats messages that may already have been processed (`amqp_basics.py`) |
| publisher-confirms | Publisher confirms: the broker acks a message once it is safely routed and, if persistent, on disk | 4 | 5 | 4 | 13 | `metric:rabbitmq_global_messages_confirmed_total`, `docs/evidence/node_failure.plain.out` | Lab: a publish to a queue whose node was down was nacked; without confirms the publisher would never know |
| confirm-throughput | Waiting for each confirm vs a window of outstanding confirms | 3 | 3 | 3 | 9 | `metric:rabbitmq_channel_messages_unconfirmed` | Lab: a misconfigured channel (`confirm_delivery` lost on reopen) silently stopped confirming (`amqp_basics.py`, first run) |
| credit-flow | Internal credit flow slows fast publishers to the speed of the queue; connections show `flow` | 3 | 4 | 3 | 10 | `cmd:rabbitmqctl list_connections name state`, `target/plugins/rabbit_common-3.13.7/ebin/credit_flow.beam` | Lab: `credit_flow_default_credit` is `{400,200}` and has no `rabbitmq.conf` key (`alarms_and_defaults.py`) |
| connection-blocked | A resource alarm blocks every publishing connection in the cluster; publishes hang | 2 | 5 | 5 | 12 | `metric:rabbitmq_alarms_memory_used_watermark`, `docs/evidence/alarms_and_defaults.py` | Lab: an alarm on `rmq3` blocked a publisher connected to `rmq1`; the publish call hung with no error |
| message-size | Large messages: `max_message_size`, frame size, and the cost per byte | 3 | 3 | 2 | 8 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#max_message_size` | |
| dead-lettering | `x-dead-letter-exchange` and the `x-death` header | 4 | 4 | 3 | 11 | `metric:rabbitmq_global_messages_dead_lettered_expired_total`, `docs/evidence/amqp_basics.py` | Lab: an expired message arrived with `x-death` reason `expired` and the original routing key |
| ttl-expiry | Message TTL, per-message expiration and queue `x-expires` | 3 | 3 | 3 | 9 | `key:x-message-ttl`, `key:x-expires` | Lab: TTL'd messages dead-letter only when they reach the head of the queue (`amqp_basics.py` uses an empty queue so the head is reached) |
| max-length | `x-max-length` and `x-overflow`: `drop-head` silently discards the oldest, `reject-publish` nacks | 3 | 4 | 4 | 11 | `metric:rabbitmq_global_messages_dead_lettered_maxlen_total`, `docs/evidence/amqp_basics.py` | Lab: drop-head kept the newest 3 of 5 and dead-lettered 2; reject-publish nacked publishes 4 and 5 (`alarms_and_defaults.py reject`) |
| retry-patterns | Delayed retries with a TTL'd retry queue and a dead-letter loop, and a parking lot | 3 | 4 | 3 | 10 | `key:x-dead-letter-routing-key` | Lab: requeue retries immediately (`amqp_basics.py` poison loop), so delayed retry needs a TTL queue |
| priority-queues | `x-max-priority` classic priority queues and their cost | 2 | 2 | 2 | 6 | `target/plugins/rabbit-3.13.7/ebin/rabbit_priority_queue.beam` | |
| policies | Policies vs `x-` arguments: one is mutable, the other fixed at declare time | 4 | 4 | 4 | 12 | `cmd:rabbitmqctl set_policy`, `docs/evidence/amqp_basics.py` | Lab: changing an argument needs delete and redeclare (`406`), while the `ha-two` policy was changed in place (`node_failure.py`) |
| cq-home-node | A classic queue lives on one node; if that node is down the queue is unavailable | 4 | 5 | 4 | 13 | `docs/evidence/node_failure.plain.out` | Lab: with the home node stopped, declare and consume failed with `404 ... process is stopped by supervisor` from every other node |
| cq-storage-version | Classic queue storage v1 vs v2 (`x-queue-version`), and what 3.13 defaults to | 2 | 3 | 4 | 9 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#classic_queue.default_version` | Lab: a new 3.13.7 queue reports `storage_version: 1`; I had expected v2 |
| lazy-queues | `x-queue-mode: lazy` and paging messages to disk | 3 | 3 | 4 | 10 | `key:x-queue-mode`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark_paging_ratio` | Lab: 4.1 still accepts `x-queue-mode: lazy` and reports it, though it no longer does anything (`amqp_basics.py` on 4.1.8) |
| msg-store-index | Message store vs queue index; small messages embedded in the index | 2 | 3 | 2 | 7 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_index_embed_msgs_below` | |
| queue-process | One queue is one Erlang process: one CPU core caps its throughput | 4 | 4 | 2 | 10 | `metric:rabbitmq_queue_process_reductions_total` | |
| long-queues | Long queues use memory and disk I/O and slow every operation; queues should be near empty | 3 | 4 | 2 | 9 | `metric:rabbitmq_queue_messages_paged_out`, `metric:rabbitmq_queue_disk_reads_total` | |
| sharding | Spreading one logical stream over many queues: consistent hash exchange | 2 | 3 | 2 | 7 | `target/plugins/rabbitmq_consistent_hash_exchange-3.13.7/ebin/rabbit_exchange_type_consistent_hash.beam` | |
| ha-policies | Classic queue mirroring with `ha-mode` (`all`, `exactly`, `nodes`) policies | 4 | 5 | 3 | 12 | `cmd:rabbitmqctl set_policy ha-two "^mq\." '{"ha-mode":"exactly","ha-params":2}'`, `docs/evidence/node_failure.mirror.out` | Lab: 3.13 accepts `ha-mode` (201) while 4.1.8 rejects it as "not recognised policy settings" (`amqp_basics.py`) |
| mirror-sync | New or restarted mirrors start empty; `ha-sync-mode` manual vs automatic | 3 | 5 | 4 | 12 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#mirroring_sync_batch_size`, `docs/evidence/node_failure.mirror.out` | Lab: with manual sync a restarted mirror came back with an empty synchronised list |
| mirror-promotion | Promotion on leader loss: `ha-promote-on-shutdown` and `ha-promote-on-failure` trade availability for safety | 2 | 5 | 5 | 12 | `key:ha-promote-on-shutdown`, `docs/evidence/unsynced_promotion.py` | Lab: a clean leader stop with only an unsynchronised mirror left the queue unavailable; a passive declare hung until the leader came back, then all 1000 messages were there |
| leader-placement | Where classic queue leaders and mirrors land: `queue_master_locator`, client-local | 3 | 4 | 3 | 10 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator` | Lab: queues declared over a connection to `rmq2` had their leader on `rmq2` (`node_failure.mirror.out`) |
| mirroring-cost | Mirroring multiplies network and disk work; `exactly` 2 vs `all` | 3 | 3 | 2 | 8 | `target/plugins/rabbit-3.13.7/ebin/gm.beam` | |
| clustering | Erlang cookie, node names, `classic_config` peer discovery, joining and leaving | 3 | 4 | 3 | 10 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#cluster_formation.classic_config.nodes.$node`, `deploy/rabbitmq/rabbitmq.conf` | Lab: `RABBITMQ_ERLANG_COOKIE` is deprecated and the node failed with `eacces` on the cookie file |
| cluster-metadata | What is replicated cluster-wide (Mnesia: definitions) vs what lives on one node (messages) | 3 | 4 | 3 | 10 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#mnesia_table_loading_retry_timeout` | Lab: the queue definition was visible from every node while its messages were unreachable (`node_failure.plain.out`) |
| partitions | Network partitions and `cluster_partition_handling`: ignore, pause_minority, autoheal | 2 | 5 | 4 | 11 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#cluster_partition_handling`, `docs/evidence/partition.sh` | The schema's commented default is `ignore`; Lab: with `pause_minority` the cut-off node stopped itself about 70 s after losing the network |
| net-ticktime | Erlang distribution heartbeats decide how fast a dead peer is noticed | 2 | 4 | 3 | 9 | `key:net_ticktime`, `docs/evidence/partition.sh` | Lab: the isolated node took about 70 s to pause, governed by `net_ticktime` (60 s), not by anything in `rabbitmq.conf` |
| memory-watermark | `vm_memory_high_watermark` and how a node decides its total memory | 3 | 5 | 4 | 12 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#total_memory_available_override_value` | Lab: under a 1 GB container limit the node computed a 9652 MB limit from host RAM (`alarms_and_defaults.py`) |
| memory-breakdown | What uses broker memory: queues, connections, binaries, mnesia, management stats | 3 | 4 | 3 | 10 | `cmd:rabbitmq-diagnostics memory_breakdown`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_calculation_strategy` | The schema offers three calculation strategies (`allocated`, `rss`, `legacy`) which report different numbers |
| disk-alarm | `disk_free_limit` and the disk alarm | 2 | 5 | 3 | 10 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#disk_free_limit.absolute`, `metric:rabbitmq_alarms_free_disk_space_watermark` | The schema warns that relative values below 1.0 "can be dangerous" |
| file-descriptors | File descriptor and socket limits on the VM (`ulimit`, systemd `LimitNOFILE`) | 2 | 4 | 2 | 8 | `metric:rabbitmq_process_max_fds`, `metric:rabbitmq_alarms_file_descriptor_limit` | |
| heartbeats | AMQP heartbeats vs TCP keepalive; detecting dead clients and dead brokers | 3 | 3 | 3 | 9 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#heartbeat` | Lab: pika's `BlockingConnection` warns that slow message processing stalls heartbeats (`amqp_basics.py` output) |
| client-recovery | Reconnecting, redeclaring topology and resuming consumers after a failure | 4 | 4 | 3 | 11 | `docs/evidence/node_failure.plain.out` | Lab: after a channel error every call on that channel failed until a new one was opened (`amqp_basics.py`) |
| connection-placement | Spreading client connections across nodes (load balancer, DNS) vs queue locality | 3 | 4 | 3 | 10 | `metric:rabbitmq_connections`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#queue_master_locator` | Lab: client-local leader placement ties a queue to whichever node the declaring client happened to reach (`node_failure.mirror.out`) |
| connection-churn | Opening a connection or channel per message: CPU, memory and file descriptors | 3 | 4 | 2 | 9 | `metric:rabbitmq_connections_opened_total`, `metric:rabbitmq_channels_opened_total` | |
| channel-leaks | Channels opened and never closed until `channel_max` or memory runs out | 3 | 4 | 2 | 9 | `metric:rabbitmq_channels`, `metric:rabbitmq_connection_channels` | |
| maintenance-mode | `rabbitmq-upgrade drain` and `revive`: moving clients and leaders off a node first | 2 | 4 | 3 | 9 | `target/sbin/rabbitmq-upgrade`, `cmd:rabbitmq-upgrade drain` | Lab: a clean stop of a leader with an unsynchronised mirror made the queue unavailable (`unsynced_promotion.py`), the case drain exists for |
| rolling-restart | Restarting or patching VMs one node at a time without losing availability | 2 | 5 | 3 | 10 | `cmd:rabbitmq-upgrade await_online_quorum_plus_one`, `cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` | Lab: restarting a mirror node moved the mirror elsewhere and left it unsynchronised (`node_failure.mirror.out`) |
| feature-flags | Feature flags gate every upgrade; all must be enabled before the next minor | 2 | 5 | 2 | 9 | `cmd:rabbitmqctl list_feature_flags`, `target/plugins/rabbit-3.13.7/ebin/rabbit_feature_flags.beam` | |
| upgrade-path | The minor-by-minor upgrade path to 3.13 and from 3.13 to 4.x | 2 | 5 | 4 | 11 | `target/sbin/rabbitmq-upgrade`, `cmd:rabbitmq-diagnostics check_if_any_deprecated_features_are_used` | 3.13.7 ships a `deprecated_features.permit` key and a check for deprecated feature use (`target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema`) |
| definitions | Exporting and importing definitions (`definitions.json`) for backups and rebuilds | 3 | 3 | 2 | 8 | `cmd:rabbitmqctl export_definitions`, `target/plugins/rabbit-3.13.7/ebin/rabbit_definitions.beam` | |
| health-checks | `rabbitmq-diagnostics` health checks and what each one actually proves | 4 | 3 | 3 | 10 | `target/sbin/rabbitmq-diagnostics`, `cmd:rabbitmq-diagnostics check_port_connectivity` | Lab: `rabbit:is_running()` stayed true for 70 s on an isolated node (`partition.sh`) |
| cli-inspection | `rabbitmqctl list_queues`, `list_connections`, `list_consumers` for live inspection | 4 | 2 | 2 | 8 | `target/sbin/rabbitmqctl` | |
| management-stats | The management plugin's stats collection, its memory cost and `rates_mode` | 3 | 3 | 3 | 9 | `target/plugins/rabbitmq_management-3.13.7/priv/schema/rabbitmq_management.schema#management.rates_mode`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#collect_statistics_interval` | Lab: queue message counts read `None` from the API for several seconds after a restart (`node_failure.plain.out`) |
| prometheus-endpoints | Aggregated `/metrics` vs `/metrics/per-object`, and the scrape cost at scale | 3 | 3 | 4 | 10 | `target/plugins/rabbitmq_prometheus-3.13.7/priv/schema/rabbitmq_prometheus.schema#prometheus.return_per_object_metrics` | Lab: per-queue metrics such as `rabbitmq_queue_messages_ready` are present on `/metrics/per-object` and aggregated away on `/metrics` |
| key-metrics | The metrics that matter: global counters, queue depth, unacked, alarms, connections | 4 | 3 | 2 | 9 | `docs/evidence/prometheus-metrics-3.13.txt`, `metric:rabbitmq_global_messages_received_total` | |
| broker-red-use | RED for message flow and USE for nodes: publish, deliver, ack rates; memory, fds, disk | 3 | 3 | 2 | 8 | `metric:rabbitmq_global_messages_delivered_total`, `metric:rabbitmq_process_resident_memory_bytes` | |
| logs | Node logs: connection closes, alarms, partitions, and log levels per category | 3 | 2 | 2 | 7 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#log.dir` | |
| throughput-tuning | Prefetch, `multiple` acks, confirm windows and connection counts at 50k msg/s | 4 | 4 | 3 | 11 | `metric:rabbitmq_channel_messages_acked_total`, `metric:rabbitmq_queue_consumer_capacity` | Lab: prefetch decides how many messages sit in a consumer (`amqp_basics.py`), so it caps throughput per consumer |
| perf-test | Benchmarking with PerfTest: rates, latency, message size, queue counts | 3 | 2 | 2 | 7 | `cmd:docker run pivotalrabbitmq/perf-test` | |
| capacity-planning | Sizing a cluster: messages per second per queue and per core, message size, backlog headroom | 3 | 4 | 3 | 10 | `metric:rabbitmq_queue_messages_bytes`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#vm_memory_high_watermark.relative` | Lab: the detected memory is not what the VM has (`alarms_and_defaults.py`) |
| shovel | Shovels move messages between queues or clusters | 2 | 3 | 2 | 7 | `target/plugins/rabbitmq_shovel-3.13.7/ebin/rabbit_shovel_worker.beam` | |
| federation | Federated exchanges and queues link clusters over WAN | 2 | 3 | 2 | 7 | `target/plugins/rabbitmq_federation-3.13.7/ebin/rabbit_federation_app.beam` | |
| rpc-reply-to | Request/reply with `reply_to`, `correlation_id` and direct reply-to | 2 | 2 | 2 | 6 | `target/plugins/rabbit-3.13.7/ebin/rabbit_direct_reply_to.beam` | |
| quorum-queues | Quorum queues: Raft replication, delivery limits, and why they replace mirroring | 2 | 4 | 3 | 9 | `target/plugins/rabbit-3.13.7/ebin/rabbit_quorum_queue.beam`, `cmd:rabbitmq-queues` | Lab: 4.1.8 accepted `x-delivery-limit` only for quorum queues (`amqp_basics.py`) |
| streams | Streams: an append-only log with offsets and replay | 1 | 2 | 2 | 5 | `target/plugins/rabbitmq_stream-3.13.7/priv/schema/rabbitmq_stream.schema` | |
| v4-changes | What 4.x removes or changes: mirroring, lazy mode, defaults such as `max_message_size` | 2 | 5 | 4 | 11 | `docs/evidence/amqp_basics.py`, `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#max_message_size` | Lab: `ha-mode` rejected on 4.1.8; `max_message_size` is 134217728 on 3.13.7 (`alarms_and_defaults.py`) |
| tls | TLS for clients and inter-node traffic | 3 | 3 | 2 | 8 | `target/plugins/rabbit-3.13.7/priv/schema/rabbit.schema#listeners.tcp` | |
| auth-backends | LDAP, OAuth 2 and HTTP auth backends | 1 | 3 | 2 | 6 | `target/plugins/rabbitmq_auth_backend_ldap-3.13.7/priv/schema/rabbitmq_auth_backend_ldap.schema` | |
| other-protocols | MQTT, STOMP and AMQP 1.0 on the same broker | 1 | 2 | 2 | 5 | `target/plugins/rabbitmq_mqtt-3.13.7/priv/schema/rabbitmq_mqtt.schema` | |
| transactions | AMQP transactions (`tx.select`) | 1 | 2 | 2 | 5 | `metric:rabbitmq_channel_messages_uncommitted` | |
| firehose-tracing | Firehose and the tracing plugin for message-level debugging | 1 | 2 | 2 | 5 | `target/plugins/rabbitmq_tracing-3.13.7/priv/schema/rabbitmq_tracing.schema` | |
| event-exchange | `amq.rabbitmq.event` for broker events | 1 | 1 | 2 | 4 | `target/plugins/rabbitmq_event_exchange-3.13.7/priv/schema/rabbitmq_event_exchange.schema` | |

Priority ≥ 12: 13 of 87 concepts (15%).

## Failure modes

Every failure mode below was either reproduced in the lab (marked **confirmed**,
with the evidence file) or is scheduled for confirmation in phase 5 before a
lesson relies on it (marked **to confirm**).

| Concept | What breaks | Symptom | Signal that shows it |
|---|---|---|---|
| connections-channels | A client opens a channel per thread on one connection and blocks it, or shares a channel across threads (**to confirm**) | Frame errors, stalled publishes, unexplained channel closes | `metric:rabbitmq_channels`, `metric:rabbitmq_connection_channels` |
| bindings | A binding is missing or uses the wrong routing key after a deploy (**confirmed**: `amqp_basics.py` unroutable) | Consumers idle, publishers report success, messages vanish | `metric:rabbitmq_global_messages_unroutable_dropped_total` rises while `metric:rabbitmq_global_messages_routed_total` falls |
| topic-routing | `*` used where `#` was needed: keys with more words stop matching (**to confirm**) | Only some message types disappear | `metric:rabbitmq_global_messages_unroutable_dropped_total`, per-queue publish rates |
| unroutable | Non-mandatory publishes to nowhere are dropped (**confirmed**) | Data loss with no errors anywhere | `metric:rabbitmq_global_messages_unroutable_dropped_total` |
| alternate-exchange | An alternate exchange with no bound queue drops anyway (**to confirm**) | Same as unroutable, despite "having an AE" | `metric:rabbitmq_global_messages_unroutable_dropped_total` |
| queue-flags | Non-durable or auto-delete queue disappears on restart or when the last consumer goes (**confirmed** for non-durable) | `NOT_FOUND` on publish to the default exchange is silent; consumers fail to subscribe | `metric:rabbitmq_queues_deleted_total`, `api:/api/queues` |
| persistence | Transient messages in a durable queue are lost on node restart (**confirmed**) | Queue depth drops after a restart | `metric:rabbitmq_queue_messages_persistent` vs `metric:rabbitmq_queue_messages` |
| declare-equivalence | A deploy declares a queue with a new argument; every instance crashes on `406` (**confirmed**) | Service crash-loops on startup after a config change | client error logs; `metric:rabbitmq_channels_closed_total` |
| channel-errors | Code keeps using a closed channel (**confirmed**) | Every publish after the first error fails | `metric:rabbitmq_channels_closed_total` |
| vhosts-permissions | A user lacks write permission on an exchange (**to confirm**) | `403 ACCESS_REFUSED` closes the channel | `metric:rabbitmq_channels_closed_total`, node log |
| manual-acks | Auto-ack consumers lose in-flight messages when they crash (**to confirm** with auto-ack; manual-ack redelivery **confirmed**) | Missing orders after a consumer restart, no errors | `metric:rabbitmq_global_messages_delivered_consume_auto_ack_total` |
| nack-requeue | Requeue on every failure creates a hot loop (**confirmed**) | High CPU on one node, nothing processed | `metric:rabbitmq_global_messages_redelivered_total` |
| prefetch | Prefetch 0 or very high: one consumer hoards the backlog while others idle (**confirmed**) | Uneven consumer load, high latency, memory growth in one consumer | `metric:rabbitmq_queue_messages_unacked`, `metric:rabbitmq_channel_messages_unacked` |
| redelivery | Consumers that skip redelivered messages lose data, or that trust them as duplicates double-process (**to confirm**) | Missing or duplicated side effects | `metric:rabbitmq_global_messages_redelivered_total` |
| poison-messages | One bad message requeued forever (**confirmed**: 16,700 deliveries in 3 s) | Queue depth flat, consumers 100% busy, throughput collapses | `metric:rabbitmq_global_messages_redelivered_total` ≈ `metric:rabbitmq_global_messages_delivered_total` |
| consumer-timeout | Slow handlers exceed 30 min; channel closed with `PRECONDITION_FAILED` and messages redelivered (**to confirm** with a short timeout) | Periodic consumer disconnects, duplicate work | `metric:rabbitmq_channels_closed_total`, `metric:rabbitmq_global_messages_redelivered_total` |
| consumer-utilisation | Consumers too slow for the publish rate (**to confirm**) | Backlog grows steadily | `metric:rabbitmq_queue_consumer_utilisation` below 1, `metric:rabbitmq_queue_messages_ready` rising |
| single-active-consumer | Ordering assumed across several consumers (**to confirm**) | Out-of-order processing | per-message sequence checks in the consumer |
| at-least-once | Non-idempotent consumer processes a redelivered message twice (**to confirm**) | Double charges, duplicate rows | `metric:rabbitmq_global_messages_redelivered_total` |
| publisher-confirms | Publishing without confirms to an unavailable queue (**confirmed**: nack with confirms) | Silent message loss during node failures | `metric:rabbitmq_global_messages_received_confirm_total` vs `metric:rabbitmq_global_messages_received_total` |
| confirm-throughput | Synchronous confirm per message caps a publisher at a few hundred msg/s (**to confirm** with PerfTest) | Publisher can't keep up, broker idle | `metric:rabbitmq_global_messages_confirmed_total` rate flat while CPU is low |
| credit-flow | A slow queue throttles its publishers' connections to `flow` (**to confirm**) | Publish latency rises with no alarm | `cmd:rabbitmqctl list_connections name state` shows `flow` |
| connection-blocked | Memory or disk alarm blocks every publisher in the cluster (**confirmed**) | Publishers hang with no error; consumers keep draining | `metric:rabbitmq_alarms_memory_used_watermark`, connections in state `blocked` |
| message-size | Large messages exhaust memory and slow everything (**to confirm**) | Memory alarm with a modest message count | `metric:rabbitmq_queue_messages_bytes`, `metric:rabbitmq_connection_incoming_bytes_total` |
| dead-lettering | DLX set but nothing bound to it: dead letters are dropped (**to confirm**) | Rejected messages disappear | `metric:rabbitmq_global_messages_unroutable_dropped_total` |
| ttl-expiry | TTL'd messages behind a long-lived head never expire (**to confirm**) | Retry delays much longer than configured | `metric:rabbitmq_global_messages_dead_lettered_expired_total` lagging |
| max-length | `drop-head` discards the oldest messages silently during a backlog (**confirmed**) | Missing old messages; no publisher errors | `metric:rabbitmq_global_messages_dead_lettered_maxlen_total`, queue depth pinned at the limit |
| retry-patterns | A retry loop with no cap circulates forever (**to confirm**) | Same message ids processed hundreds of times | `x-death` count, `metric:rabbitmq_global_messages_dead_lettered_expired_total` |
| policies | Two policies match; the higher priority silently wins and drops mirroring or limits (**to confirm**) | A queue unexpectedly unmirrored | `api:/api/queues` `effective_policy_definition` |
| cq-home-node | The home node of an unmirrored queue goes down (**confirmed**) | `404 NOT_FOUND ... process is stopped by supervisor` for that queue only | `api:/api/queues` `state: stopped`; publishes nacked |
| cq-storage-version | Assuming v2 behaviour on v1 queues (**confirmed**: v1 is the 3.13.7 default) | Memory and I/O profile unlike the docs being followed | `api:/api/queues` `storage_version` |
| lazy-queues | A large backlog held in RAM until the paging threshold, then a burst of disk writes (**to confirm**) | Memory sawtooth, latency spikes during paging | `metric:rabbitmq_queue_messages_paged_out`, `metric:rabbitmq_queue_disk_writes_total` |
| msg-store-index | Messages just above `queue_index_embed_msgs_below` go to the shared store (**to confirm**) | Different disk usage per message size | `metric:rabbitmq_queue_index_write_ops_total` |
| queue-process | One hot queue saturates one core while the others idle (**to confirm** with PerfTest) | Throughput ceiling per queue regardless of cluster size | `metric:rabbitmq_queue_process_reductions_total`, per-node CPU |
| long-queues | Backlog of millions: paging, slow restarts, slow mirror sync (**to confirm**) | Slow consumers, long node boot, sync stalls | `metric:rabbitmq_queue_messages`, `metric:rabbitmq_queue_disk_reads_total` |
| sharding | Hashing on a skewed key overloads one shard (**to confirm**) | One queue backs up while siblings are empty | per-queue `metric:rabbitmq_queue_messages_ready` |
| ha-policies | A queue named outside the policy pattern is unmirrored (**to confirm**) | Loses availability on node failure though "we mirror everything" | `api:/api/queues` `policy` empty |
| mirror-sync | Restarted mirror stays unsynchronised with manual sync (**confirmed**); automatic sync of a large queue blocks it (**to confirm**) | Queue unresponsive during sync, or false sense of redundancy | `api:/api/queues` `synchronised_slave_nodes`, `cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` |
| mirror-promotion | Clean leader shutdown with only unsynchronised mirrors: queue unavailable (**confirmed**); unclean failure promotes and loses messages (**to confirm** with `ha-promote-on-failure`) | Clients hang on one queue during maintenance | `api:/api/queues` state, client timeouts |
| leader-placement | Most leaders on one node because clients connect there (**to confirm**) | One node hot, others idle | per-node `metric:rabbitmq_queues`, per-node CPU |
| mirroring-cost | `ha-mode: all` on a 3+ node cluster triples network and disk work (**to confirm**) | Lower throughput than expected | inter-node traffic `metric:erlang_vm_dist_node_queue_size_bytes` |
| clustering | Wrong cookie or hostname: node can't join (**confirmed**: cookie `eacces`) | Node starts standalone; queues split across "clusters" | `cmd:rabbitmqctl cluster_status` |
| cluster-metadata | Definitions survive, messages don't (**confirmed**) | Queue exists everywhere but is unusable | `api:/api/queues` state |
| partitions | Partition with `ignore`: both sides accept writes, then diverge (**to confirm**); with `pause_minority` the minority stops (**confirmed**) | Split brain, or a node that stops serving | `cmd:rabbitmq-diagnostics cluster_status` partitions, node log |
| net-ticktime | Slow detection of a dead peer (**confirmed**: ~70 s) | Operations hang for about a minute before failover | node log `node down` timestamps |
| memory-watermark | Wrong detected memory sets an alarm far too high or too low (**confirmed**: host RAM used) | OOM kill before any alarm, or alarms at low load | `metric:rabbitmq_resident_memory_limit_bytes` vs VM RAM |
| memory-breakdown | Memory consumed by connections or management stats, not queues (**to confirm**) | Memory alarm with near-empty queues | `cmd:rabbitmq-diagnostics memory_breakdown` |
| disk-alarm | Disk free below limit blocks publishers (**to confirm**) | Same as memory alarm | `metric:rabbitmq_alarms_free_disk_space_watermark` |
| file-descriptors | Too many connections exhaust fds (**to confirm**) | New connections refused | `metric:rabbitmq_process_open_fds` near `metric:rabbitmq_process_max_fds` |
| heartbeats | Heartbeat disabled: half-open connections linger; or a busy client misses heartbeats (**to confirm**) | Ghost connections and consumers holding unacked messages | `metric:rabbitmq_connections`, `metric:rabbitmq_queue_messages_unacked` |
| client-recovery | Client reconnects but does not redeclare or resume consuming (**to confirm**) | Consumers silently gone after a failover | `metric:rabbitmq_queue_consumers` drops to 0 |
| connection-placement | All clients on one node through a sticky load balancer (**to confirm**) | One node's CPU and memory far above the others | per-node `metric:rabbitmq_connections` |
| connection-churn | A connection per publish (**to confirm**) | High CPU, fd churn, latency | `metric:rabbitmq_connections_opened_total` rate |
| channel-leaks | Channels never closed (**to confirm**) | Rising memory, eventually `channel_max` errors | `metric:rabbitmq_channels` rising |
| maintenance-mode | Node stopped without draining (**confirmed** via unsynced promotion) | Queue unavailable during routine patching | `api:/api/queues` state |
| rolling-restart | Restart the next node before mirrors resynchronise (**to confirm**) | Messages lost or queue unavailable during patching | `cmd:rabbitmq-diagnostics check_if_node_is_mirror_sync_critical` |
| feature-flags | Upgrade attempted with flags disabled (**to confirm**) | New node refuses to start or join | node log, `cmd:rabbitmqctl list_feature_flags` |
| upgrade-path | Skipping a minor or upgrading to 4.x with mirrored queues (**to confirm** on 4.1.8) | Node fails to boot; policies rejected | node log; `ha-mode` rejected (**confirmed** on 4.1.8) |
| definitions | Rebuilding a cluster without exported definitions (**to confirm**) | Hours of manual topology recreation | `cmd:rabbitmqctl export_definitions` |
| health-checks | A liveness check that passes on a paused or isolated node (**confirmed**: `is_running` true for 70 s) | Load balancer keeps sending traffic to a broken node | `cmd:rabbitmq-diagnostics check_running` vs `cmd:rabbitmq-diagnostics check_local_alarms` |
| management-stats | Stats collection consumes memory at high object counts (**to confirm**) | Management UI slow, memory in `mgmt_db` | `cmd:rabbitmq-diagnostics memory_breakdown` |
| prometheus-endpoints | Per-object scraping of tens of thousands of queues (**to confirm**) | Scrape timeouts, CPU spikes every scrape interval | scrape duration in VictoriaMetrics |
| key-metrics | Watching only queue depth, missing redelivery storms and unroutable drops (**confirmed** via the poison and unroutable runs) | Incidents found by customers first | `metric:rabbitmq_global_messages_redelivered_total`, `metric:rabbitmq_global_messages_unroutable_dropped_total` |
| broker-red-use | Alerts on averages hide one hot node or queue (**to confirm**) | Cluster "healthy" while one queue backs up | per-node and per-queue breakdowns |
| throughput-tuning | Acking one by one with tiny prefetch caps consumers (**to confirm** with PerfTest) | Throughput far below expected, broker idle | `metric:rabbitmq_queue_consumer_utilisation`, `metric:rabbitmq_channel_messages_acked_total` |
| capacity-planning | No headroom for a backlog: a downstream outage pushes the cluster into a memory alarm (**to confirm**) | Publishers blocked cluster-wide after a consumer outage | `metric:rabbitmq_queue_messages_bytes`, memory alarm |
| shovel | A shovel without confirms loses messages on reconnect (**to confirm**) | Gaps after a WAN blip | shovel status in `cmd:rabbitmqctl shovel_status` |
| federation | Federation link down: upstream backlog grows (**to confirm**) | Messages pile up upstream | `cmd:rabbitmqctl federation_status` |
| quorum-queues | Migrating without accounting for quorum queue memory and disk use (**to confirm** on 4.1.8) | Higher resource use after migration | `metric:rabbitmq_queue_messages_bytes` |
| v4-changes | Upgrading to 4.x with `ha-mode` policies and lazy settings in place (**confirmed**: `ha-mode` rejected) | Lost HA after upgrade; boot failures | `cmd:rabbitmq-diagnostics check_if_any_deprecated_features_are_used` |
| tls | Expired certificate on clients or between nodes | Clients cannot connect; cluster splits | node log, client TLS errors |
| auth-backends | LDAP outage blocks all new connections | Connection failures across services | node log |

## Observable surface

| Source | How to read it | Latency | Attribution |
|---|---|---|---|
| Broker state (queues, exchanges, bindings, consumers, policies) | management HTTP API `api:/api/queues/{vhost}`, `api:/api/bindings/{vhost}`, `api:/api/consumers/{vhost}` | message counts refresh every `collect_statistics_interval` (5 s); topology is immediate | one vhost per run (`run-<id>`) |
| Message flow (what a learner's code published, delivered, lost, duplicated) | a lab-owned verifier: publishes numbered messages or consumes the learner's output queue and compares sequence numbers | immediate | vhost, plus a run id header on every message |
| Client behaviour | learner process output and exit code; exceptions raised by `pika` | immediate | the run |
| Metrics | `rabbitmq_prometheus` on `:15692` (`/metrics` and `/metrics/per-object`), scraped into VictoriaMetrics every 5 s | 5–15 s | per-object metrics carry a `vhost` label |
| Node state | `cmd:rabbitmq-diagnostics` and `cmd:rabbitmqctl` executed in the node containers | immediate | node |
| Faults | the scenario's fault controller (pause, kill, disconnect a node; alarm; slow consumers; bad publishers) with timestamps | immediate | experiment or incident id |

## Deliberate gaps

| Concept | Reason |
|---|---|
| streams | The team runs classic queues; streams are covered by one read lesson in the 4.x module as an option, not taught hands-on. |
| auth-backends | Deployment-specific (LDAP, OAuth providers); out of scope for a broker course without the team's identity provider. |
| other-protocols | MQTT, STOMP and AMQP 1.0 are not used by the team; the course is AMQP 0-9-1. |
| transactions | `tx.select` is superseded by publisher confirms and rarely used; mentioned in the confirms lesson only. |
| firehose-tracing | Too costly to enable at 50k msg/s; mentioned as a last resort in the debugging lesson only. |
| event-exchange | Rarely used; the same events are visible in metrics and logs. |
| priority-queues | Rare with classic queues at this scale and costly; mentioned in the queue arguments lesson only. |
| rpc-reply-to | Not part of a queue-based pipeline; one quiz question in the patterns lesson. |
| federation | The team runs one site; cross-cluster moves are taught with a shovel in the migration lesson, and federation is mentioned there as the multi-site option. |
| tls | Certificates are environment-specific; covered as a read lesson with the config keys and failure symptoms, not as a hands-on exercise, because the lab cannot model the team's PKI. |
