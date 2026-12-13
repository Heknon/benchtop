---
title: Throttled, not failing
summary: Predict what a producer offering 1 MB/s sees when its client id gets a 200 KB/s quota, then measure throughput, throttle time and errors.
kind: experiment
stage: failure
minutes: 8
concepts: [quotas]
assumes: [Client statistics]
sources:
  - target/kafka-4.3.2-src/server-common/src/main/java/org/apache/kafka/server/config/QuotaConfig.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
experiment:
  hypothesis: A 200 KB/s producer quota on its client id does not slow a producer that offers 1 MB/s; at most the excess fails with errors.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="throttled",metric="delivered_kb_per_s"})'
    label: KB/s acknowledged (last 10 s)
    threshold: 800
    direction: below
  baseline_s: 20
  inject: {lab: {trial: throttled, rate: 1000, size: 1000, quota_bytes: 200000, quota_at_s: 20, quota_until_s: 60, total_s: 80}}
  duration_s: 90
  recovery_s: 20
quiz:
  questions:
    - id: delivered
      kind: value
      prompt: With the quota of 200 KB/s on its client id, how many KB/s did the producer get acknowledged?
      window: [62, 78]
      options:
        - {id: none, label: "Under 150 KB/s", max: 150}
        - {id: quota, label: "150 to 400 KB/s", min: 150, max: 400}
        - {id: more, label: "400 to 800 KB/s", min: 400, max: 800}
        - {id: all, label: "800 KB/s or more", min: 800}
      explanation: "About 580 KB/s here. A client quota applies on each broker separately: the producer wrote to partitions led by three brokers, each allowing it 200 KB/s, so the cluster-wide ceiling was about 600 KB/s."
      hint: The dip in the middle of the fault window, once it has settled.
    - id: throttle
      prompt: "While the quota is on, what does the broker do with a produce request that pushes the producer over 200 KB/s?"
      options:
        - {id: a, label: "Accepts it, then returns a throttle time and stops reading from that connection for that long"}
        - {id: b, label: "Rejects it with an error, and the producer retries it after retry.backoff.ms"}
        - {id: c, label: "Accepts the bytes up to the quota and drops the rest of the batch"}
        - {id: d, label: "Moves the client to a slower listener until its rate is back under the quota"}
      answer: a
      explanation: "The broker accepts the request, computes how long the client must wait to be back under its rate, sends that throttle time in the response and mutes the connection. librdkafka reported it as `brokers.*.throttle`: about 400 to 440 ms on average over 10 s here, swinging between roughly 30 ms and 1,000 ms per window."
    - id: errors
      prompt: How many delivery reports came back with an error while the quota was on?
      options:
        - {id: "zero", label: "None"}
        - {id: few, label: "A few, for the batches sent over the quota"}
        - {id: many, label: "Most of them, as the queue overflowed"}
        - {id: all, label: "All of them, until the quota was lifted"}
      answer: "zero"
      explanation: "None, in every run here. A quota never rejects a produce request: it delays it. The records the broker would not take yet waited in the producer's queue, which grew to about 15,000 records (15 MB) by the time the quota was lifted, and then drained. With the default 300 s `delivery.timeout.ms` none expired."
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: "Delivered throughput fell from 1,000 to about 580 KB/s, well under the 800 KB/s line, with no errors at all. A throttled client is slow, not failing, so error-rate alerts stay quiet."
    - id: notice
      prompt: Which signal would have shown this producer was throttled before its queue filled up?
      options:
        - {id: a, label: "Its statistics: brokers.*.throttle above zero, and msg_cnt climbing"}
        - {id: b, label: "Delivery reports with THROTTLING_QUOTA_EXCEEDED errors"}
        - {id: c, label: "Broker logs showing produce requests rejected for the client id"}
        - {id: d, label: "The topic's under-replicated partition count going up"}
      answer: a
      explanation: "The broker reports the throttle time in every response, and librdkafka exposes it as `brokers.*.throttle`; the queue (`msg_cnt`) grows as records wait. THROTTLING_QUOTA_EXCEEDED belongs to controller mutation quotas (creating topics too fast), not to byte-rate quotas, and replication is unaffected."
---

A nightly export job that used to finish in twenty minutes suddenly starts taking three
hours. Its error rate is flat at zero, every delivery callback reports success, and the
brokers look nearly idle. A month earlier, the platform team configured byte-rate quotas
on batch jobs to keep them from starving interactive services.

## How Kafka byte-rate quotas work

A **quota** caps how fast a client may produce or consume bytes on a broker. Operators
configure `producer_byte_rate` and `consumer_byte_rate` per user, per `client.id`, or per
user + `client.id` pair using `kafka-configs.sh`:

```sh
kafka-configs.sh --bootstrap-server "$KAFKA_BOOTSTRAP" \
  --command-config admin.properties \
  --alter --entity-type clients --entity-name nightly-export \
  --add-config producer_byte_rate=200000
```

Two design details determine what a throttled client actually experiences:

1. **Quotas are enforced per broker, not cluster-wide.** Each broker independently
   measures a client's byte rate over a sliding window (11 samples of
   `quota.window.size.seconds`, 1 s each by default). If a producer writes across
   partitions led by multiple brokers, each broker enforces its own quota independently.
2. **Quotas delay requests rather than rejecting them.** When a produce request pushes a
   client over its byte-rate limit on a broker, the broker still processes the request,
   calculates how long the client must pause to bring its rolling average back under the
   quota (`throttle_time_ms`), includes that delay in the response, and mutes the client's
   socket channel for that duration:

```text
Producer                         Broker (quota: 200 KB/s)
  |                                |
  |--- ProduceRequest ------------>| accepts batch, measures rate
  |                                | over quota -> computes delay
  |<-- ProduceResponse ------------| includes throttle_time_ms
  |    (mutes socket for delay)    |
  |  [queues new records in RAM]   |
  |    (channel unmuted)           |
  |--- next ProduceRequest ------->|
```

While the broker mutes the connection and the client pauses, new records produced by your
application wait in the client's in-memory buffer (`msg_cnt`). They stay queued until the
broker accepts them or until `delivery.timeout.ms` (300 s by default) expires.

In librdkafka statistics, broker throttling shows up directly in
`brokers.<name>.throttle` (milliseconds, with `avg` and `max` per interval) alongside a
growing `msg_cnt`.

> [!NOTE]
> `THROTTLING_QUOTA_EXCEEDED` is an error code used for **controller mutation quotas**
> (such as creating or deleting topics too rapidly), not for `producer_byte_rate` or
> `consumer_byte_rate` quotas. Byte-rate quotas work through `throttle_time_ms` delays.

## The experiment

This trial runs a producer offering 1,000 records/s of 1,000 bytes each (~1 MB/s) under a
dedicated `client.id` to a 3-partition topic spread across three brokers. At 20 s, the
lab applies a 200 KB/s `producer_byte_rate` quota to that `client.id`; at 60 s, it removes
the quota:

```text
0s       20s quota set (applies shortly after)  60s removed   80s
|--1 MB/s--|------------- throttled ------------|-- drains ---|
```

## Common traps

- **Alerting only on delivery errors.** A client slowed down by a byte-rate quota can run
  at a fraction of its normal speed while error-rate dashboards stay completely green.
- **Treating `producer_byte_rate` as a cluster-wide cap.** Because each broker enforces
  the quota independently, a client writing to partitions led by multiple brokers gets a
  higher combined ceiling than the single-broker figure.
- **Assuming quotas have no memory impact on the client.** Backpressure shifts unread
  records into the producer's queue (`msg_cnt`); if the quota stays tighter than your
  input rate for longer than `delivery.timeout.ms`, queued records eventually time out.

## Try it

Before starting the trial, predict what acknowledged throughput the producer will achieve
while the 200 KB/s per-broker quota is active across three brokers, what happens to
delivery errors, and whether the hypothesis will hold.

### What to look for

Watch the acknowledged throughput curve (KB/s) after the quota is applied around the 20 s
mark (the config change takes a few seconds to propagate). Note what level throughput
settles at relative to both 200 KB/s and the 800 KB/s steady-state line, and watch what
happens to the backlog once the quota is lifted at 60 s.
