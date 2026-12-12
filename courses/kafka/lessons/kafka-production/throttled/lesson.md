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

The nightly export job started taking three hours instead of twenty minutes. It logged no
errors, its delivery reports were all successful, and the brokers were nearly idle. A month
earlier, the platform team had put quotas on the client ids of batch jobs.

## How a byte-rate quota works

A **quota** caps a client's traffic on a broker. `producer_byte_rate` (and
`consumer_byte_rate`) is set per user, per client id, or per both, with
`kafka-configs.sh`:

```sh
kafka-configs.sh --bootstrap-server "$KAFKA_BOOTSTRAP" --command-config admin.properties \
  --alter --entity-type clients --entity-name nightly-export \
  --add-config producer_byte_rate=200000
```

Each broker measures the client's rate over 11 windows of 1 s (`quota.window.size.seconds`)
and enforces it on its own: three brokers each allow 200 KB/s. A request that pushes the
client over its rate is still accepted. The broker answers with a **throttle time**,
mutes the connection for that long, and the client also waits before sending to that
broker again. Nothing fails; everything takes longer.

librdkafka reports the throttle time per broker in its statistics, as
`brokers.<name>.throttle` (ms, `avg` and `max` per window). Records the client cannot send
yet stay in its queue (`msg_cnt`) until `delivery.timeout.ms` (300 s by default) runs out.

## The experiment

The trial offers 1,000 records of 1,000 bytes per second, about 1 MB/s, from a producer
with its own client id to a 3-partition topic. 20 s in, it sets a 200 KB/s
`producer_byte_rate` on that client id; at 60 s it removes it:

```text
0s       20s quota set (applies ~10 s later)   60s removed   80s
|--1 MB/s--|------------- throttled ----------|-- drains --|
```

## Common traps

- Alerting only on errors. A throttled producer reports none.
- Reading the quota as cluster-wide. It is per broker; the effective limit grows with
  the number of brokers the client writes to.
- Assuming a quota protects the client. The backlog lives in the client's memory, and
  with a short `delivery.timeout.ms` it turns into lost records after all.

## Try it

Before you start, decide what the producer gets acknowledged while the quota is on, what
throttle time it sees, and how many delivery errors it reports.

### What to look for

The line drops from 1,000 KB/s about 30 s in (the CLI that sets the quota takes a few
seconds) and settles near 580 KB/s: 585 and 579 KB/s over the window in two runs here,
with throttle time averaging 403 and 439 ms and zero errors. After the quota is lifted the
queued records drain in a burst of over 2 MB/s.
