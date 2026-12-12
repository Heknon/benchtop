---
title: Reviewing a producer config
summary: Review five producer configurations from real services and say what each one risks.
kind: quiz
stage: judgment
minutes: 6
concepts: [idempotence, batching-compression, delivery-timeout, replication-acks]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ACKS_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG
quiz:
  questions:
    - id: payments
      prompt: |
        A payments producer (confluent-kafka) to a topic with replication factor 3 and
        `min.insync.replicas=2`:

        ```python
        Producer(client_config(acks="all", max_in_flight_requests_per_connection=5))
        ```

        What is the main risk in review?
      options:
        - {id: dup-order, label: "Retries can duplicate and reorder payments: idempotence is off"}
        - {id: loss, label: "Acknowledged payments can be lost when the leader fails"}
        - {id: slow, label: "Five requests in flight overload the broker under load"}
        - {id: none, label: "None: acks=all with min.insync.replicas=2 covers everything"}
      answer: dup-order
      hint: Which of the settings a Java developer takes for granted is off by default in librdkafka?
      explanation: >-
        acks=all with a floor of 2 makes acknowledged records durable. But librdkafka is not
        idempotent by default, so a timed-out request that the broker did store is written
        again on retry, and with several in flight it lands behind later records. Add
        enable_idempotence=True.
    - id: metrics
      prompt: |
        A service ships 50000 small metric points a second to one topic:

        ```python
        Producer(client_config(acks="all", linger_ms=0, compression_type="none"))
        ```

        The brokers' request rate is the highest in the cluster. What change helps most?
      options:
        - {id: batch, label: "linger_ms around 20 with compression, so requests carry many points"}
        - {id: acks1, label: "acks=1, so each request is answered before replication"}
        - {id: partitions, label: "Triple the partition count, so requests spread over brokers"}
        - {id: inflight, label: "max_in_flight_requests_per_connection=1, to pace the producer"}
      answer: batch
      hint: The problem is the number of requests, not the number of points.
      explanation: >-
        With no linger, batches are as small as the producer's timing allows, so each
        request carries a few points and pays the full per-request cost. A short linger
        collects hundreds per request, and compression works far better on big batches.
    - id: checkout
      prompt: |
        A checkout API must confirm or reject an order within 3 s. Its producer uses the
        defaults, including `delivery.timeout.ms=300000` (librdkafka's `message.timeout.ms`).
        During a broker failover, what do users see?
      options:
        - {id: hang, label: "Requests wait for a delivery report that may take up to 5 minutes"}
        - {id: error, label: "A clear error after 3 s, because the API timeout cancels the record"}
        - {id: lost, label: "Orders confirmed at once and dropped silently by the client"}
        - {id: fast, label: "Nothing: failover takes milliseconds and retries hide it"}
      answer: hang
      hint: How long does the client keep retrying a record before it gives up?
      explanation: >-
        The producer retries a record until its delivery timeout. An API that waits for the
        delivery report inherits that wait. Set the delivery timeout to fit the time the API
        can spend, and decide what to do with records that time out.
    - id: batch-job
      prompt: |
        A nightly job produces 2 million records and ends with:

        ```python
        producer.flush(5)
        sys.exit(0)
        ```

        What should the review say?
      options:
        - {id: check, label: "Check what flush returns and exit non-zero if records are left"}
        - {id: fine, label: "Fine: flush waits until every record is delivered"}
        - {id: remove, label: "Remove flush: librdkafka delivers the queue on exit"}
        - {id: poll, label: "Call poll(5) instead, which waits for delivery more reliably"}
      answer: check
      hint: What does flush return when its time runs out?
      explanation: >-
        flush(timeout) returns the number of records still queued when it gives up. Five
        seconds may not be enough for the tail of 2 million records, and exiting 0 then hides
        the loss. Give it time and act on the return value.
    - id: shared-topic
      prompt: |
        A Python service starts writing to a topic that a Java service already writes to,
        with the same keys. Its producer uses the defaults. What breaks?
      options:
        - {id: partitions, label: "Each key's records split across two partitions, losing order"}
        - {id: auth, label: "The Java service's records become unreadable to Python consumers"}
        - {id: dup, label: "Both services' records are deduplicated against each other"}
        - {id: nothing, label: "Nothing: the key alone decides the partition in every client"}
      answer: partitions
      hint: Both clients hash the key, but do they use the same hash?
      explanation: >-
        librdkafka's default partitioner is CRC32-based (consistent_random); the Java client
        uses murmur2. Most keys land on different partitions, so one key's records are split
        and per-key order is gone. Set partitioner="murmur2_random".
---

Every question is a producer configuration from a code review. For each,
work out what happens in production: on a broker failover, on a timeout, at
exit, or under load. The defaults matter as much as the settings you can
see: librdkafka and the Java client differ on idempotence, partitioning and
batching.
