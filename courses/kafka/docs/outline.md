# Course outline: Apache Kafka 4.3 for application developers

Built from `docs/concept-map.md`. Every lesson runs against the lab's real Kafka 4.3.2
cluster (three brokers, three dedicated KRaft controllers, min.insync.replicas 2), a
Connect worker and a schema registry (Apicurio Registry 3.4, through its Confluent-compatible API) where a track says so, and every check
reads what the cluster, the run's topics or the learner's program actually did. Client
lessons are Python with confluent-kafka 2.16.2; the Streams track is Java 21, single-file
programs against the jars in the Kafka install.

## Tracks

| Track id | Title | For whom | Requires |
|---|---|---|---|
| kafka-basics | Kafka from zero | anyone who will write code against Kafka and has not yet | none |
| kafka-producing | Producing without losing data | anyone who writes producers or reviews them | none |
| kafka-consuming | Consuming correctly | anyone who writes consumers or reviews them | none |
| kafka-eos | Delivery guarantees and transactions | developers whose consumers have side effects, or who were told "Kafka is exactly once" | none |
| kafka-data | Data contracts and integration | developers who share topics with other teams, or move data in and out with Connect | schema registry (Apicurio Registry 3.4, through its Confluent-compatible API) for the schemas module; a Connect worker for the connect module |
| kafka-streams | Kafka Streams | developers building stateful stream processing on the JVM | a JDK 21 in the runner (lab-provided) |
| kafka-production | Clients in production | developers taking a Kafka service to production: security, performance, testing | none |
| kafka-incidents | Incidents | everyone; the capstone, on the shared order platform | the shared scenario (lab-managed) |

## Lessons

### Module: kafka-basics/model: The log, partitions and keys

- **Assumes:** Python basics
- **Skip if:** you can say why two consumer groups both read every record, and which records Kafka keeps in order

Stage is one of `happy` (use it correctly), `options` (the settings people
use), `failure` (something breaks; fix or diagnose it), `judgment` (when to use
it, when not, what it costs) and `capstone` (incidents). Order lessons by stage.

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-basics/first-records | Your first records | code | happy | 8 | log-model, cli-tools | nothing | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/kafka_2.13-4.3.2/bin/kafka-console-consumer.sh` | a Python producer and consumer | the verifier counts the records on the run's topic; the learner's consumer printed every one of them |
| kafka-basics/two-groups-one-log | Two groups, one log | code | happy | 7 | log-model, consumer-groups | Your first records | `target/kafka-4.3.2-src/storage/src/main/java/org/apache/kafka/storage/internals/log/UnifiedLog.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG` | two consumers in different groups | both groups' committed offsets reach the log end; each processed all records |
| kafka-basics/keys-and-partitions | Keys choose partitions | code | happy | 8 | keys-partitioning, partition-ordering | Your first records | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java` | a producer that keys order events by order id | every order's events are on one partition, in sequence order |
| kafka-basics/offsets | Offsets, log start and log end | code | options | 7 | offsets | Your first records | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java`, `target/kafka_2.13-4.3.2/bin/kafka-get-offsets.sh` | a program that prints earliest, latest and for-time offsets per partition | printed offsets equal the Admin API's `list_offsets` |
| kafka-basics/where-ordering-ends | Where ordering ends | quiz | failure | 5 | partition-ordering | Keys choose partitions | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java` | answers | answer key |

### Module: kafka-basics/topics: Topics as resources

- **Assumes:** the log model
- **Skip if:** you create topics in code with explicit partitions and configs, and know what adding partitions does to keys

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-basics/create-topics-in-code | Creating topics from code | code | happy | 8 | admin-api, partition-count | Your first records | `target/confluent_kafka-2.16.2/src/confluent_kafka/admin/__init__.py`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG` | `AdminClient.create_topics` with partitions, replication and configs | the topic exists with 6 partitions, replication factor 3 and the asked retention |
| kafka-basics/accidental-topics | The topic nobody meant to create | code | failure | 6 | admin-api | Creating topics from code | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ALLOW_AUTO_CREATE_TOPICS_CONFIG` | a consumer that fails fast on a missing topic instead of creating it | no stray topic under the run prefix; the program exits non-zero with `UNKNOWN_TOPIC_OR_PART` |
| kafka-basics/retention | Retention deletes unread data | experiment | failure | 10 | retention, offsets | Offsets, log start and log end | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_BYTES_CONFIG` | a prediction for a consumer that resumes after retention ran | measured log start offset versus the group's committed offset; outcome |
| kafka-basics/adding-partitions | Adding partitions moves keys | experiment | failure | 8 | partition-count, keys-partitioning | Keys choose partitions | `docs/evidence/client_failure_modes.py`, `target/kafka_2.13-4.3.2/bin/kafka-topics.sh` | a prediction of how many keys move from 3 to 6 partitions | measured share of keys that changed partition |
| kafka-basics/choosing-partition-count | Choosing a partition count | quiz | judgment | 6 | partition-count, consumer-groups | Keys choose partitions | `target/kafka_2.13-4.3.2/bin/kafka-topics.sh` | answers | answer key |

### Module: kafka-basics/durability: Durability from the producer's side

- **Assumes:** the log model
- **Skip if:** you can say what `acks=all` waits for and what `min.insync.replicas` refuses

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-basics/acks-and-isr | acks, replicas and min.insync.replicas | code | happy | 8 | replication-acks | Your first records | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ACKS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_IN_SYNC_REPLICAS_CONFIG` | a producer with `acks=all` to a topic with min.insync.replicas 2 | topic config; every delivery report succeeded; the client's statistics show `acks=-1` |
| kafka-basics/broker-loss | When a broker dies mid-write | experiment | failure | 12 | replication-acks, delivery-timeout, unclean-election | acks, replicas and min.insync.replicas | `docs/evidence/client_failure_modes.py`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java` | a prediction for `acks=1` and `acks=all` when the leader is killed | sequence gaps per setting after the controller kills the leader |
| kafka-basics/durability-settings | Topic durability settings | quiz | judgment | 5 | replication-acks, unclean-election | acks, replicas and min.insync.replicas | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#UNCLEAN_LEADER_ELECTION_ENABLE_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_IN_SYNC_REPLICAS_CONFIG` | answers | answer key |
| kafka-basics/cli-debugging | Debugging from the command line | task | options | 7 | cli-tools, consumer-lag | Your first records | `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh`, `target/kafka_2.13-4.3.2/bin/kafka-get-offsets.sh`, `target/kafka_2.13-4.3.2/bin/kafka-console-consumer.sh` | answers found with the CLI: a group's lag, a record's value at an offset | per-run answer key |

### Module: kafka-producing/delivery: Delivery reports and the local queue

- **Assumes:** your first records
- **Skip if:** your producers read every delivery report, flush on shutdown and handle a full queue

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-producing/delivery-reports | Delivery reports, poll and flush | code | happy | 8 | producer-delivery | Your first records | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/confluent_kafka-2.16.2/src/confluent_kafka/src/Producer.c` | a producer that counts delivered and failed records in a callback | the printed counts equal the topic's count; exit code 0 |
| kafka-producing/lost-on-exit | The records lost at exit | code | failure | 7 | producer-delivery | Delivery reports, poll and flush | `docs/evidence/client_failure_modes.py`, `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | a fix to a script that returns before its records are sent | all records on the topic |
| kafka-producing/queue-full | Queue full | code | failure | 8 | producer-backpressure | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#BUFFER_MEMORY_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_BLOCK_MS_CONFIG`, `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | a producer that handles `BufferError` by serving delivery reports and retrying | every sequence number on the topic; no gaps |
| kafka-producing/delivery-timeout | When delivery gives up | code | failure | 10 | delivery-timeout, replication-acks | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#DELIVERY_TIMEOUT_MS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#RETRIES_CONFIG` | a producer that saves timed-out records for replay during an injected broker outage | every sequence is on the topic or in the learner's replay file; none lost |

### Module: kafka-producing/throughput: Batching, compression and size

- **Assumes:** delivery reports
- **Skip if:** you have tuned `linger.ms` and compression with measurements, and handled a record over the size limit

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-producing/linger-and-batching | Linger, batch size and throughput | experiment | options | 10 | batching-compression | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#LINGER_MS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#BATCH_SIZE_CONFIG` | a hypothesis about records per request at three `linger.ms` values | measured records per request and latency from client statistics |
| kafka-producing/compression | Compression on the wire | code | options | 7 | batching-compression | Linger, batch size and throughput | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#COMPRESSION_TYPE_CONFIG`, `target/kafka_2.13-4.3.2/bin/kafka-dump-log.sh` | a producer that compresses with zstd | batches on the partition use zstd; bytes on disk below a measured bound |
| kafka-producing/large-messages | Large messages | code | failure | 8 | message-size | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MAX_MESSAGE_BYTES_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_REQUEST_SIZE_CONFIG` | a claim-check producer: large payloads stored aside, a reference produced | no failed deliveries; every reference resolves to its payload |

### Module: kafka-producing/duplicates: Duplicates, order and placement

- **Assumes:** delivery reports
- **Skip if:** you know whether your client is idempotent by default and how your keys are hashed

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-producing/idempotent-producer | The idempotent producer | code | failure | 8 | idempotence | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG`, `target/kafka_2.13-4.3.2/bin/kafka-transactions.sh` | a producer that stays duplicate-free under injected request timeouts | no repeated sequence numbers on the topic; producer state registered on the partition |
| kafka-producing/retries-that-reorder | Retries that reorder | experiment | failure | 10 | retry-reordering, idempotence | The idempotent producer | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#MAX_IN_FLIGHT_REQUESTS_PER_CONNECTION` | a prediction of per-key inversions with and without idempotence | measured inversions in the run's topic |
| kafka-producing/partitioner-mismatch | Two clients, two partitions | code | failure | 8 | keys-partitioning | Keys choose partitions | `docs/evidence/partitioner_mismatch.py`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2` | a Python producer whose key placement matches the Java service's | each key's partition equals the Java reference producer's |

### Module: kafka-producing/metadata: Headers and timestamps

- **Assumes:** delivery reports
- **Skip if:** you put tracing and schema metadata in headers and set event time on records

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-producing/headers | Headers for metadata | code | options | 6 | headers-timestamps | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/header/internals/RecordHeaders.java` | records with trace id, source and content-type headers | every record carries the three headers with valid values |
| kafka-producing/event-time | Event time on the record | code | options | 7 | headers-timestamps | Headers for metadata | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MESSAGE_TIMESTAMP_TYPE_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java` | records whose timestamp is the event's time | record timestamps equal the events' times; `offsets_for_times` finds them |
| kafka-producing/producer-review | Reviewing a producer config | quiz | judgment | 6 | idempotence, batching-compression, delivery-timeout, replication-acks | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ACKS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG` | answers | answer key |

### Module: kafka-consuming/groups: The poll loop and commits

- **Assumes:** your first records
- **Skip if:** your consumers commit after processing, handle a new group's start position and close cleanly

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-consuming/poll-loop | The poll loop | code | happy | 8 | consumer-groups, offset-commits | Your first records | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG` | a consumer loop that handles errors and closes the consumer | every record processed; offsets committed to the end; the member left the group (no member after exit) |
| kafka-consuming/scaling-a-group | More consumers than partitions | experiment | failure | 8 | consumer-groups | The poll loop | `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh` | a prediction for six consumers on four partitions | measured assigned partitions per member |
| kafka-consuming/commit-after-processing | Commit after processing | code | failure | 10 | offset-commits, delivery-semantics | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ENABLE_AUTO_COMMIT_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_COMMIT_INTERVAL_MS_CONFIG` | a consumer that commits only processed offsets and survives an injected crash | every record is in the sink after the crash and restart |
| kafka-consuming/where-a-group-starts | Where a new group starts | code | failure | 7 | auto-offset-reset | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_OFFSET_RESET_CONFIG`, `docs/evidence/client_failure_modes.py` | a consumer that processes the backlog already on the topic | every pre-existing record processed |
| kafka-consuming/out-of-range | Offsets that no longer exist | quiz | failure | 5 | retention, auto-offset-reset | Where a new group starts | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#RETENTION_MS_CONFIG` | answers | answer key |

### Module: kafka-consuming/liveness: Liveness and rebalances

- **Assumes:** the poll loop, commits
- **Skip if:** you can keep a slow consumer in its group and commit correctly when partitions are revoked

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-consuming/slow-processing | Slower than max.poll.interval.ms | code | failure | 10 | poll-liveness | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG`, `docs/evidence/client_failure_modes.py` | a consumer that processes slow records without being evicted | no `_MAX_POLL_EXCEEDED` in the run; group generation unchanged; each record processed once |
| kafka-consuming/commit-on-revoke | Committing on revoke | code | failure | 10 | rebalancing, offset-commits | Commit after processing | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerRebalanceListener.java`, `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | an `on_revoke` callback that commits processed offsets | no record processed twice across the injected rebalance |
| kafka-consuming/cooperative-rebalancing | Eager versus cooperative rebalancing | experiment | options | 10 | rebalancing | Committing on revoke | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/CooperativeStickyAssignor.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#PARTITION_ASSIGNMENT_STRATEGY_CONFIG` | a prediction of how long processing stops when a member joins | measured pause per member under each strategy |
| kafka-consuming/new-group-protocol | The new consumer group protocol | code | options | 7 | group-protocol | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_PROTOCOL_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/internals/AsyncKafkaConsumer.java` | a consumer on `group.protocol=consumer` with server-side assignment | the group's type is `consumer` in `describe_consumer_groups`; every record processed |
| kafka-consuming/static-membership | Restarts without rebalances | code | options | 7 | static-membership | Committing on revoke | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_INSTANCE_ID_CONFIG` | a consumer with `group.instance.id` that restarts | assignment unchanged across the restart; no other member's partitions moved |

### Module: kafka-consuming/operating: Lag, replay and parallelism

- **Assumes:** the poll loop
- **Skip if:** you read per-partition lag, replay from a time and parallelise processing without losing records

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-consuming/reading-lag | Reading consumer lag | code | happy | 7 | consumer-lag | The poll loop | `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh`, `target/confluent_kafka-2.16.2/src/confluent_kafka/admin/__init__.py` | a program that prints per-partition lag from the Admin API | printed lag equals the verifier's, per partition |
| kafka-consuming/replay-from-time | Replaying from a point in time | code | options | 8 | seek-replay | Offsets, log start and log end | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java`, `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | a consumer that seeks with `offsets_for_times` | the first record processed is the first at or after the time; none earlier |
| kafka-consuming/resetting-a-group | Resetting a group's offsets | task | failure | 7 | seek-replay | Reading consumer lag | `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh` | a group reset to a timestamp with the CLI, after stopping its members | committed offsets equal the expected offsets per partition |
| kafka-consuming/parallel-processing | Parallel processing without losing records | code | failure | 12 | consumer-concurrency, offset-commits | Commit after processing | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/confluent_kafka-2.16.2/src/confluent_kafka/src/Consumer.c` | a worker pool that keeps per-key order and commits only finished prefixes | all records processed; per-key order kept; none lost after the injected crash |

### Module: kafka-consuming/failures: Bad records and retries

- **Assumes:** the poll loop, commits
- **Skip if:** your consumers park undeserialisable records and retry with delay without blocking the partition

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-consuming/poison-pill | A record that cannot be read | code | failure | 9 | poison-pill, serialization | The poll loop | `target/confluent_kafka-2.16.2/src/confluent_kafka/deserializing_consumer.py`, `target/confluent_kafka-2.16.2/src/confluent_kafka/error.py` | a consumer that sends undeserialisable records to a dead-letter topic and moves on | partition fully consumed; bad records in the DLT with an error header |
| kafka-consuming/retry-topics | Retry topics with delay | code | failure | 12 | retry-dlt, idempotent-consumer | A record that cannot be read | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG` | a retry-topic consumer that honours a not-before header and caps attempts | transient failures succeed after the delay; permanent ones reach the DLT after N attempts; main-topic lag stays near zero |
| kafka-consuming/share-groups | Share groups: queues on Kafka | code | options | 8 | share-groups | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/KafkaShareConsumer.java`, `target/confluent_kafka-2.16.2/src/confluent_kafka/src/ShareConsumer.c`, `target/kafka-4.3.2-src/group-coordinator/src/main/java/org/apache/kafka/coordinator/group/GroupConfig.java` | a share consumer that accepts or rejects each record | accepted records counted once; rejected records redelivered up to the delivery limit |
| kafka-consuming/choosing-a-pattern | Choosing a consumption pattern | quiz | judgment | 6 | consumer-groups, share-groups, retry-dlt, consumer-concurrency | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/KafkaShareConsumer.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#GROUP_ID_CONFIG` | answers | answer key |

### Module: kafka-eos/semantics: Guarantees you write yourself

- **Assumes:** commit after processing
- **Skip if:** your sinks are idempotent and you can say which guarantee a given consumer gives

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-eos/idempotent-sink | An idempotent sink | code | happy | 9 | idempotent-consumer, delivery-semantics | Commit after processing | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | a consumer that upserts by event id into the run's SQLite sink | after the injected replay, sink rows equal distinct event ids |
| kafka-eos/offsets-with-results | Storing offsets with the results | code | options | 10 | idempotent-consumer, seek-replay | An idempotent sink | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/admin/OffsetSpec.java` | a consumer that stores offsets in the sink's transaction and seeks on assignment | exactly one row per record after a crash; no group commits used |
| kafka-eos/which-guarantee | Which guarantee does this code give? | quiz | judgment | 6 | delivery-semantics | Commit after processing | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ENABLE_AUTO_COMMIT_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG` | answers | answer key |

### Module: kafka-eos/transactions: Transactions

- **Assumes:** the idempotent producer, commit after processing
- **Skip if:** you have run consume-transform-produce with transactions and know what fences a producer

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-eos/transactional-producer | The transactional producer | code | happy | 8 | transactions | The idempotent producer | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTIONAL_ID_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java` | a producer that writes to two topics atomically and aborts invalid batches | a read_committed verifier sees only whole batches, on both topics |
| kafka-eos/read-committed | Reading only committed data | code | failure | 7 | read-committed | The transactional producer | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ISOLATION_LEVEL_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#DEFAULT_ISOLATION_LEVEL` | a fix to a consumer configured to read uncommitted data | the consumer processed none of the aborted records |
| kafka-eos/consume-transform-produce | Consume, transform, produce exactly once | code | options | 12 | eos-pipeline | The transactional producer | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java` | a pipeline that commits offsets with `send_offsets_to_transaction` | after the injected crash, output equals input one-to-one under read_committed |
| kafka-eos/zombie-fencing | Zombies and fencing | code | failure | 10 | zombie-fencing, eos-pipeline | Consume, transform, produce exactly once | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/TransactionManager.java` | an instance that treats `PRODUCER_FENCED` as fatal and exits | the fenced instance exits non-zero within seconds; output complete and duplicate-free |
| kafka-eos/hanging-transactions | A transaction that never ends | task | failure | 8 | hanging-transaction, transactions | Reading only committed data | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTION_TIMEOUT_CONFIG`, `target/kafka_2.13-4.3.2/bin/kafka-transactions.sh` | the hanging transaction found and aborted with `kafka-transactions.sh` | a read_committed consumer moves past the old last stable offset; the producer id given matches |

### Module: kafka-eos/outbox: Writing to a database and Kafka

- **Assumes:** an idempotent sink
- **Skip if:** you have built a transactional outbox or use CDC for events

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-eos/dual-writes | The dual-write problem | experiment | failure | 8 | outbox-cdc, delivery-semantics | An idempotent sink | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java` | a prediction for a crash between the database commit and the produce | measured rows without events and events without rows |
| kafka-eos/transactional-outbox | The transactional outbox | code | options | 12 | outbox-cdc, idempotent-consumer | The dual-write problem | `target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/ValueToKey.java`, `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java` | an outbox table written in the business transaction, and a relay that publishes it | every committed row's event on the topic, deduplicated by id; none for rolled-back rows |
| kafka-eos/when-exactly-once | When exactly-once is worth it | quiz | judgment | 6 | delivery-semantics, transactions, eos-pipeline, streams-eos | Consume, transform, produce exactly once | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#PROCESSING_GUARANTEE_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTIONAL_ID_CONFIG` | answers | answer key |

### Module: kafka-data/formats: Serialization and Schema Registry

- **Assumes:** your first records; Schema Registry (lab-provided)
- **Skip if:** you produce with a registry serializer and have evolved a schema without breaking a consumer

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-data/bytes-on-the-wire | Serializers and the bytes on the wire | code | happy | 7 | serialization | Your first records | `target/confluent_kafka-2.16.2/src/confluent_kafka/serialization/__init__.py`, `target/confluent_kafka-2.16.2/src/confluent_kafka/serializing_producer.py` | a `SerializingProducer` with a string key and JSON values | the verifier decodes every record; keys are UTF-8 strings |
| kafka-data/avro-with-registry | Avro with Schema Registry | code | happy | 10 | schema-registry, serialization | Serializers and the bytes on the wire | `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py`, `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py` | a producer with `AvroSerializer` | the subject is registered; every record starts with magic byte 0 and a valid schema id |
| kafka-data/reading-registry-records | Reading registry-framed records | code | failure | 7 | schema-registry | Avro with Schema Registry | `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py` | a fix to a plain consumer so it decodes registry-framed Avro | every record decoded; no errors |
| kafka-data/evolving-a-schema | Evolving a schema safely | code | failure | 10 | schema-evolution | Avro with Schema Registry | `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py` | a new schema version that adds a field with a default under BACKWARD | version 2 accepted; the old consumer reads new records |
| kafka-data/compatibility-modes | Compatibility modes and upgrade order | quiz | judgment | 6 | schema-evolution | Evolving a schema safely | `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py` | answers | answer key |

### Module: kafka-data/compaction: Compacted topics and event design

- **Assumes:** creating topics from code
- **Skip if:** you have rebuilt state from a compacted topic, deletes included

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-data/compacted-topics | Compacted topics as tables | code | happy | 9 | compaction | Creating topics from code | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#CLEANUP_POLICY_CONFIG`, `target/kafka-4.3.2-src/storage/src/main/java/org/apache/kafka/storage/internals/log/LogCleaner.java` | a compacted topic and a producer of latest state per key | after compaction runs, one record per key with the latest value |
| kafka-data/tombstones | Deleting with tombstones | code | failure | 8 | compaction | Compacted topics as tables | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#DELETE_RETENTION_MS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#MIN_COMPACTION_LAG_MS_CONFIG` | a consumer that rebuilds a cache and honours tombstones | the rebuilt cache equals the expected state; deleted keys absent |
| kafka-data/entity-order | Keeping an entity's events in order | code | failure | 8 | event-design, partition-ordering | Keys choose partitions | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/TopicConfig.java#CLEANUP_POLICY_CONFIG` | a producer that puts every order event on one topic keyed by order id | per-order event order preserved for every order |
| kafka-data/designing-events | Designing events and keys | quiz | judgment | 7 | event-design, partition-ordering | Keys choose partitions | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java` | answers | answer key |

### Module: kafka-data/connect: Kafka Connect for developers

- **Assumes:** your first records; a Connect worker (lab-provided)
- **Skip if:** you have written connector configs with converters, transforms and a DLQ

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-data/first-connector | Your first connector | config | happy | 8 | connect-basics | Your first records | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java`, `target/kafka_2.13-4.3.2/bin/connect-distributed.sh` | a FileStreamSource connector config | the connector is RUNNING; the topic holds the file's lines in order |
| kafka-data/converters | Converters and schemas.enable | config | failure | 8 | converters | Your first connector | `target/kafka_2.13-4.3.2/config/connect-distributed.properties#value.converter.schemas.enable` | a sink config that reads an application's plain JSON | the task is RUNNING; every record reached the sink |
| kafka-data/transforms | Single message transforms | config | options | 7 | smts | Your first connector | `target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/InsertField.java`, `target/kafka-4.3.2-src/connect/transforms/src/main/java/org/apache/kafka/connect/transforms/ValueToKey.java` | a config with `ValueToKey` and `InsertField` | output records are keyed by id and carry the inserted field |
| kafka-data/connect-errors | Bad records in a sink | config | failure | 8 | connect-errors | Converters and schemas.enable | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java#ERRORS_TOLERANCE_CONFIG`, `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG` | `errors.tolerance` with a DLQ and context headers | good records in the sink; bad ones in the DLQ with error headers |
| kafka-data/cdc-or-outbox | CDC, outbox or produce from the app? | quiz | judgment | 6 | outbox-cdc, connect-basics | Your first connector | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java` | answers | answer key |

### Module: kafka-streams/basics: Topologies and testing

- **Assumes:** reading Java; your first records
- **Skip if:** you have written and tested a Kafka Streams topology

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-streams/first-topology | Your first topology | code | happy | 9 | streams-basics | Your first records | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_ID_CONFIG` | a Java app that filters and reshapes order events | the output topic holds exactly the expected transformed records |
| kafka-streams/topology-test-driver | Testing with TopologyTestDriver | code | happy | 8 | streams-testing | Your first topology | `target/kafka-4.3.2-src/streams/test-utils/src/main/java/org/apache/kafka/streams/TopologyTestDriver.java` | a topology plus tests run with `TopologyTestDriver` | the learner's tests pass; hidden inputs through the same driver match |
| kafka-streams/serdes | Serdes everywhere | code | failure | 7 | streams-serdes | Your first topology | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#DEFAULT_KEY_SERDE_CLASS_CONFIG`, `docs/evidence/StreamsMissingSerde.java` | a fix to a word count that fails at startup | the app starts; counts are correct |
| kafka-streams/application-id | What application.id owns | quiz | options | 5 | streams-basics, ktable-state | Your first topology | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_ID_CONFIG` | answers | answer key |

### Module: kafka-streams/state: State, tables and joins

- **Assumes:** your first topology
- **Skip if:** you have aggregated into a KTable and joined a stream to a table

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-streams/aggregations | Counting and aggregating | code | happy | 9 | ktable-state | Your first topology | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/state/internals/RocksDBStore.java` | an aggregation from `groupByKey` to a KTable | the final value per key on the output topic is correct |
| kafka-streams/record-cache | Why you see fewer updates | experiment | failure | 8 | ktable-state | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#STATESTORE_CACHE_MAX_BYTES_CONFIG`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#COMMIT_INTERVAL_MS_CONFIG` | a prediction of output records for N inputs at two cache sizes | measured output count per setting |
| kafka-streams/repartitioning | Re-keying and repartition topics | code | failure | 9 | repartitioning | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/processor/internals/StreamsPartitionAssignor.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java` | a re-keyed aggregation with a named repartition topic | the repartition topic has the expected name under the app id; results correct |
| kafka-streams/joins | Joining streams and tables | code | options | 10 | streams-joins | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/JoinWindows.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java` | a stream-table enrichment join | every enriched record matches the expected join |
| kafka-streams/joins-that-miss | Joins that miss | code | failure | 9 | streams-joins, repartitioning | Joining streams and tables | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/processor/internals/StreamsPartitionAssignor.java` | a fix to a join that drops records | join output count and content equal the expected |

### Module: kafka-streams/time: Windows and time

- **Assumes:** counting and aggregating
- **Skip if:** you have used windows with grace periods and know when a window closes

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-streams/windows | Tumbling and hopping windows | code | happy | 9 | windowing | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/TimeWindows.java` | a windowed count | output per window equals the expected counts |
| kafka-streams/event-time | Event time and timestamp extractors | code | options | 8 | streams-time | Tumbling and hopping windows | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#DEFAULT_TIMESTAMP_EXTRACTOR_CLASS_CONFIG` | an extractor that reads event time from the payload | records fall into windows by event time |
| kafka-streams/late-records | Late records and grace | code | failure | 10 | windowing, streams-time | Tumbling and hopping windows | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/TimeWindows.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/Suppressed.java` | grace and `suppress` so each window emits one final result | one final result per window; late records within grace counted |
| kafka-streams/session-windows | Session windows | code | options | 8 | windowing | Tumbling and hopping windows | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/SessionWindows.java` | sessions with an inactivity gap | session counts and bounds match |

### Module: kafka-streams/production: Streams in production

- **Assumes:** counting and aggregating
- **Skip if:** you run Streams apps with exception handlers, exactly_once_v2 and standbys

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-streams/bad-records | One bad record stops the app | code | failure | 9 | streams-errors | Your first topology | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/errors/DeserializationExceptionHandler.java`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#ERRORS_DEAD_LETTER_QUEUE_TOPIC_NAME_CONFIG` | handler configuration that continues and sends bad records to the DLQ | the app is RUNNING at the end; bad records are in the DLQ |
| kafka-streams/exactly-once | Exactly-once in Streams | code | failure | 9 | streams-eos | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#PROCESSING_GUARANTEE_CONFIG` | an `exactly_once_v2` app that survives an injected crash | final counts exact after the crash |
| kafka-streams/restoring-state | Scaling out and restoring state | experiment | failure | 10 | streams-scaling | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#NUM_STANDBY_REPLICAS_CONFIG`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#NUM_STREAM_THREADS_CONFIG` | a prediction of time to first output after a failover, with and without a standby | measured time to first output per setting |
| kafka-streams/interactive-queries | Querying state from your service | code | options | 9 | streams-scaling | Counting and aggregating | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_SERVER_CONFIG`, `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KTable.java` | a read-only store query printed by the app | printed values equal the expected state |
| kafka-streams/streams-or-consumer | Streams, a plain consumer, or something else? | quiz | judgment | 6 | streams-basics, ktable-state | Your first topology | `target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/KStream.java` | answers | answer key |

### Module: kafka-production/security: Security from the client side

- **Assumes:** your first records
- **Skip if:** your clients connect with SASL_SSL and you can read an authorization error

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-production/connecting-securely | Connecting with TLS and SASL | code | happy | 8 | client-security | Your first records | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/SaslConfigs.java#SASL_MECHANISM`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/SslConfigs.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/CommonClientConfigs.java#SECURITY_PROTOCOL_CONFIG` | a client config for SASL_SSL with SCRAM | produce and consume succeed on the secured listener as the run's user |
| kafka-production/hanging-connections | A client that hangs on connect | code | failure | 7 | client-security | Connecting with TLS and SASL | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/CommonClientConfigs.java#SECURITY_PROTOCOL_CONFIG` | a fix to a client whose protocol does not match the listener | the program connects and exits 0 within the time limit |
| kafka-production/authorization-errors | Authorization errors | task | failure | 8 | authorization | Connecting with TLS and SASL | `target/kafka_2.13-4.3.2/bin/kafka-acls.sh`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java` | the minimal prefixed ACLs that let an app produce and consume | the app produces and consumes; the lab's attempts on another prefix are refused |

### Module: kafka-production/performance: Performance and observability

- **Assumes:** delivery reports, the poll loop
- **Skip if:** you measure client throughput and read client statistics

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-production/client-statistics | Client statistics | code | happy | 8 | client-observability | Delivery reports, poll and flush | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_METRICS_PUSH_CONFIG`, `target/kafka_2.13-4.3.2/bin/kafka-client-metrics.sh` | a `stats_cb` that reports round-trip time and queue depth | printed values agree with the runner's capture of the same statistics |
| kafka-production/measuring-clients | Measuring throughput and latency | experiment | options | 10 | client-tuning, batching-compression | Linger, batch size and throughput | `target/kafka_2.13-4.3.2/bin/kafka-producer-perf-test.sh`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#FETCH_MIN_BYTES_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_PARTITION_FETCH_BYTES_CONFIG` | a hypothesis about consumer fetch settings and end-to-end latency | measured latency percentiles per setting |
| kafka-production/hot-partitions | Finding a hot partition | task | failure | 8 | hot-partitions, consumer-lag | Reading consumer lag | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java`, `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh` | the hot partition and key identified, and a key choice that spreads load | answers match; re-run with the new key shows no partition above a share bound |
| kafka-production/throttled | Throttled, not failing | experiment | failure | 8 | quotas | Client statistics | `target/kafka-4.3.2-src/server-common/src/main/java/org/apache/kafka/server/config/QuotaConfig.java`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java` | a prediction of what a client over its quota sees | measured throttle time and errors |

### Module: kafka-production/engineering: Testing, async and failover

- **Assumes:** delivery reports
- **Skip if:** you unit-test Kafka code without a cluster and run clients in asyncio services

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-production/mock-cluster | Unit tests with the mock cluster | code | happy | 8 | client-testing | Delivery reports, poll and flush | `target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi` | tests that use librdkafka's mock cluster | the learner's tests pass on the reference code and fail on the lab's mutated copies |
| kafka-production/asyncio | Kafka in an asyncio service | code | options | 9 | async-python | Delivery reports, poll and flush | `target/confluent_kafka-2.16.2/src/confluent_kafka/aio/producer/_AIOProducer.py` | a service that produces with `AIOProducer` | every record delivered; event-loop lag stays under a measured bound |
| kafka-production/after-a-failover | Consuming after a cluster failover | quiz | failure | 6 | multi-cluster | The poll loop | `target/kafka-4.3.2-src/connect/mirror/src/main/java/org/apache/kafka/connect/mirror/MirrorSourceConnector.java` | answers | answer key |
| kafka-production/readiness-review | A production readiness review | quiz | judgment | 8 | client-security, idempotence, offset-commits, poll-liveness | The poll loop | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG` | answers | answer key |

### Module: kafka-incidents/incidents: Incidents on the order platform

- **Assumes:** the paths' core tracks; each incident names the lessons it builds on
- **Skip if:** never; these are the capstone

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| kafka-incidents/frozen-dashboard | The frozen dashboard | incident | capstone | 15 | hanging-transaction, read-committed, consumer-lag | A transaction that never ends | `target/kafka_2.13-4.3.2/bin/kafka-transactions.sh`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTION_TIMEOUT_CONFIG` | when, where, what and evidence | answers against the injected fault; evidence command output names the open producer |
| kafka-incidents/double-charges | Charged twice | incident | capstone | 15 | poll-liveness, rebalancing, idempotent-consumer | Slower than max.poll.interval.ms | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerRebalanceListener.java` | when, where, what and evidence | answers against the injected fault; evidence shows the group's generation climbing |
| kafka-incidents/one-tenant-behind | One customer is always late | incident | capstone | 15 | hot-partitions, consumer-lag, keys-partitioning | Finding a hot partition | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/internals/BuiltInPartitioner.java`, `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh` | when, where, what and evidence | answers; evidence shows one partition's lag growing |
| kafka-incidents/missing-orders | Orders that never arrived | incident | capstone | 15 | auto-offset-reset, consumer-groups | Where a new group starts | `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#AUTO_OFFSET_RESET_CONFIG`, `target/kafka_2.13-4.3.2/bin/kafka-consumer-groups.sh` | when, where, what and evidence | answers; evidence shows a new group whose first committed offsets skip the backlog |
| kafka-incidents/stuck-partition | The partition that stopped | incident | capstone | 15 | poison-pill, schema-evolution, consumer-lag | A record that cannot be read | `target/confluent_kafka-2.16.2/src/confluent_kafka/deserializing_consumer.py`, `target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/avro.py` | when, where, what and evidence | answers; evidence reads the offending record's schema id |
| kafka-incidents/partner-orders-stuck | Partner orders never ship | incident | capstone | 15 | keys-partitioning, partition-ordering, streams-joins | Two clients, two partitions | `docs/evidence/partitioner_mismatch.py`, `target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/utils/Utils.java#murmur2` | when, where, what and evidence | answers; evidence shows one order id on two partitions |
| kafka-incidents/silent-sink | The warehouse is short | incident | capstone | 15 | connect-errors, converters | Bad records in a sink | `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java#ERRORS_TOLERANCE_CONFIG`, `target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/SinkConnectorConfig.java#DLQ_TOPIC_NAME_CONFIG` | when, where, what and evidence | answers; evidence compares topic and sink counts and reads the connector config |

## Capstone incidents

The shared scenario is an order platform: `checkout` (Python producer of Avro orders
to `orders`, plus a `created` update on `order-updates`), `payments` (Python consumer
group on `orders` that calls a payment-provider stub and writes `paid` updates),
`notifications` (an email per order), `fulfilment` (Kafka Streams, joins `created` and
`paid` updates into `shipments`), `ledger` (transactional consume-process-produce into
`ledger-entries`), `dashboard` (read_committed consumer of `ledger-entries`),
`warehouse-sink` (a Connect FileStreamSink writing the warehouse file, a stand-in for a
database table) and a Java `partner-api` service.
Faults are time-boxed and expire on their own.

| id | Symptom brief | Hidden fault | Fault | Misleading symptom | Signals | When / where / what | Evidence |
|---|---|---|---|---|---|---|---|
| kafka-incidents/frozen-dashboard | "Revenue on the dashboard stopped moving about twenty minutes ago. Orders are still coming in and checkout is green. Three deploys went out this morning: dashboard, warehouse-sink, ledger." | `ledger` opens a transaction and stalls without commit or abort; the read_committed `dashboard` cannot pass the last stable offset | `ledger-txn-hang` | the dashboard's consumer looks broken (its lag grows, its logs are quiet) and the dashboard was deployed today | `dashboard` lag on `ledger-entries`; last stable offset below the high watermark; `cmd:kafka-transactions.sh find-hanging` | when: the transaction's start time; where: ledger; what: an open transaction holds read_committed readers | `cmd:kafka-transactions.sh --bootstrap-server kafka:9092 describe-producers --topic ledger-entries --partition 0` showing an open transaction older than the others |
| kafka-incidents/double-charges | "Some customers were charged twice this afternoon. Not many, but finance noticed. The payment provider says their API was slow for a while." | the provider stub slows; `payments` processing exceeds `max.poll.interval.ms`; members are evicted, uncommitted batches are reprocessed after each rebalance | `provider-latency` | the provider's slowness looks like the cause of duplicates (a provider-side retry bug) | `payments` group generation and member churn; `_MAX_POLL_EXCEEDED` in `payments` logs; duplicate charge ids in the sink | when: latency start; where: payments consumer config and processing time; what: eviction and reprocessing, not provider retries | `cmd:kafka-consumer-groups.sh --describe --group payments --state` repeated, showing rebalancing and a changing member set |
| kafka-incidents/one-tenant-behind | "Acme Corp's orders take minutes to show up as paid. Everyone else is fine. Total lag on payments is only a few hundred." | a bulk import keyed by tenant id sends most traffic to one partition; its one consumer cannot keep up | `tenant-hot-key` | total group lag is modest and consumer CPU looks normal on average | per-partition lag on `payments`; byte rate per partition; key distribution on the topic | when: import start; where: the partition holding tenant `acme`; what: a hot key on one partition | `cmd:kafka-consumer-groups.sh --describe --group payments` showing one partition with most of the lag |
| kafka-incidents/missing-orders | "Orders placed between roughly 09:00 and 09:20 never got confirmation emails. We shipped three changes to notifications this morning: a template change, a logging change and a config cleanup." | the config cleanup renamed `group.id`; the new group started at `latest` and skipped the records produced while it was down | `notifications-group-renamed` | the template change is the obvious suspect for missing emails | consumer groups list (an old group with lag frozen, a new group); committed offsets of the new group | when: the restart; where: notifications config (group id); what: a new group starting at latest | `cmd:kafka-consumer-groups.sh --list` and `--describe` on both groups, showing the old group's frozen lag |
| kafka-incidents/stuck-partition | "Payments are delayed for about a third of orders since lunchtime. The lag alert for payments is firing." | a producer deploy registered and sent a record with an incompatible schema to one partition; `payments` cannot deserialize it and retries forever | `incompatible-schema-record` | the alert is for the whole group, which suggests a slow or crashed consumer | lag on one partition only, stuck at a fixed offset; deserialization errors in `payments` logs; the record's schema id | when: the bad record's timestamp; where: the partition and offset; what: a poison record from an incompatible schema | `cmd:kafka-console-consumer.sh --partition N --offset M --max-messages 1` and the schema id in its first bytes |
| kafka-incidents/partner-orders-stuck | "Orders placed through partners are paid but never ship. Web orders ship fine. It started after this morning's releases." | the Java `partner-api` writes partner orders' `created` updates keyed by order id with murmur2; `payments` (Python, librdkafka's default partitioner) writes their `paid` updates to other partitions; the `fulfilment` Streams join only matches records on the same partition, so partner orders never join | `partner-partitioner-mismatch` | the `fulfilment` Streams join looks broken; a Streams version bump went out this week | partitions of one order id across producers; fulfilment join output | when: partner-api release; where: producer partitioners; what: same key, two partitions | `cmd:kafka-console-consumer.sh --property print.partition=true --property print.key=true` filtered to one partner order id, showing two partitions |
| kafka-incidents/silent-sink | "The warehouse database has fewer orders than the orders topic for today. No errors anywhere, the connector is RUNNING." | the sink was redeployed with `errors.tolerance=all` and no DLQ; a producer started sending plain JSON, which the sink's converter rejects and drops | `sink-drops-plain-json` | the connector is RUNNING and its logs show no errors at the default level | topic versus sink counts; connector config; records without the schema envelope | when: the producer change; where: warehouse-sink config and converter; what: tolerated errors dropped with no DLQ | `cmd:curl connect:8083/connectors/warehouse-sink/config` showing `errors.tolerance=all` and no `errors.deadletterqueue.topic.name` |

## Decisions

- **Eight tracks, not seven.** Kafka has three APIs a developer meets (clients, Streams, Connect) and the client half splits naturally into producing, consuming and guarantees. Connect is folded into `kafka-data` as a module rather than an eighth track of its own, because developers meet it as "how data gets in and out", next to schemas.
- **Every track id is prefixed `kafka-`.** `incidents`, `basics`-style names are taken by other courses.
- **Python for clients, Java for Streams.** Kafka Streams has no Python API; making the Streams track Java (single-file programs, no build tool) is honest about the ecosystem. The outline kinds stay within the shared set: Streams lessons are `code` with a Java runtime; Connect lessons are `config` (a connector JSON posted to the worker).
- **Share groups are taught as options, not as a default.** librdkafka 2.16 marks its share consumer "Preview", and in the evidence run one of two members received all 30 records. The lesson's checks grade acknowledgement and redelivery, which do not depend on distribution, and phase 5 measures distribution before the prose claims anything about it.
- **Replication lessons need dedicated controllers.** In combined mode, killing two of three nodes also lost the controller quorum, so `acks=all` timed out instead of failing with `NOT_ENOUGH_REPLICAS`. The lab cluster separates controllers from brokers (see `environment.md`).
- **Hours.** The full course is about 15 hours; each path is a fraction of that, computed from the Min column.
