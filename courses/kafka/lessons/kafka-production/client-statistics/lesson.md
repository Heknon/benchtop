---
title: Client statistics
summary: Turn on librdkafka's statistics, report the producer's queue depth and broker round-trip time from a stats_cb, and check them against what the lab captured.
kind: code
stage: happy
minutes: 8
concepts: [client-observability]
assumes: [Delivery reports, poll and flush]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_METRICS_PUSH_CONFIG
  - target/kafka_2.13-4.3.2/bin/kafka-client-metrics.sh
kafka:
  topics:
    - {name: orders, partitions: 3}
runtime: {timeout: 60}
hints:
  - The callback receives one JSON string per interval. Load it and look at the top-level keys and at `brokers`.
  - "`brokers` has an entry per connection, including bootstrap ones that never carry traffic. Which field tells them apart, and which tells you a window had no samples?"
  - Check the unit of `rtt` before you print it as milliseconds.
checks:
  - id: reported
    type: stats
    title: The lab received the producer's statistics, with all 20,000 orders sent
    client: producer
    path: txmsgs
    value: 20000
    fail: "The last statistics report the lab received does not show 20,000 records sent. Is every report forwarded with `kafkalab.report_stats`, including one after the last delivery?"
    pass: "The lab's copy of the last report shows 20,000 records sent."
  - id: drained
    type: stats
    title: "The last report shows an empty queue"
    client: producer
    path: msg_cnt
    value: 0
    pass: "The last report shows `msg_cnt` = 0: every record was delivered."
  - id: printed
    type: output
    title: The program printed a line per report, ending at 20,000 sent with an empty queue
    regex: "^stats: queue=0 rtt_ms=[\\d.]+ sent=20000$"
    fail: "No `stats: queue=0 rtt_ms=<ms> sent=20000` line: the printed values do not match the final report the lab captured."
    pass: "The printed lines end at queue=0 and sent=20000, as in the lab's copy."
  - id: reports
    type: output
    title: At least five reports were printed while producing
    lines: ">=5"
    line_regex: "^stats: queue=\\d+ rtt_ms=[\\d.]+ sent=\\d+$"
    pass: "Five or more statistics lines, one per 500 ms report."
  - id: rtt
    type: output
    title: The average round trip is printed in milliseconds
    number: {regex: "average rtt over the run: ([\\d.]+) ms", value: {gt: 0.1, lt: 100}}
    fail: "The average round trip printed is not between 0.1 and 100 ms. On this lab it is a few milliseconds; check the unit and which broker entries you average."
    pass: "The average broker round trip is printed in milliseconds (about 3.3 ms here)."
---

A dashboard flags the order service's producer as "slow," and the usual blame game
begins: network latency, overloaded brokers, or a sluggish application loop. You do not
have to guess. librdkafka already tracks queue depths, request round-trip times, and
delivery counts for every broker connection and partition — you just have to ask it to
emit them.

## Turning on librdkafka statistics

Set `statistics.interval.ms` and pass a `stats_cb` function in the client config. On
every interval, librdkafka formats its internal counters into a single JSON string and
enqueues it for your callback.

```text
produce() -> [ client queue ] -> [ broker socket ] -> broker
                 msg_cnt           brokers.*.rtt      txmsgs
```

Just like delivery reports, `stats_cb` is invoked on your application thread inside
`poll()` or `flush()`. A producer that calls `produce()` in a tight loop without polling
will never see a statistics callback fire.

Three fields in the JSON snapshot answer where time is going:

- **`msg_cnt`** — records currently sitting in the client's in-memory queue, produced by
  your code but not yet acknowledged by a broker. A climbing `msg_cnt` means the client is
  generating records faster than the network or brokers can absorb them.
- **`txmsgs`** — total records transmitted to brokers since the client started. Comparing
  `txmsgs` across intervals shows your actual send rate.
- **`brokers.<name>.rtt`** — request round-trip time to each broker over the last
  interval, reported in **microseconds** with `min`, `max`, `avg`, `p99`, and `cnt`
  (sample count).

Two details in `brokers` trip up almost every first implementation:

1. Bootstrap connections appear in `brokers` with `nodeid == -1` and never carry produce
   or fetch traffic.
2. An idle broker during a quiet interval reports `cnt == 0` and `avg == 0`.

Filtering both out gives you the real round-trip time of active brokers in milliseconds:

```python
def on_stats(stats_json: str) -> None:
    kafkalab.report_stats(stats_json)
    s = json.loads(stats_json)
    live = [
        b["rtt"]["avg"] / 1000
        for b in s["brokers"].values()
        if b["nodeid"] >= 0 and b["rtt"]["cnt"] > 0
    ]
    ...

producer = Producer(
    kafkalab.client_config(statistics_interval_ms=500, stats_cb=on_stats)
)
```

In this lab, `kafkalab.report_stats(stats_json)` forwards each snapshot so the checker
can verify your numbers against the raw report. In production, `on_stats` is where you
update Prometheus gauges or emit StatsD metrics.

Java clients expose equivalent metrics through JMX. Modern Kafka clusters also support
client metrics push (`enable.metrics.push`, enabled by default): when an operator creates
a subscription with `kafka-client-metrics.sh`, clients periodically push telemetry to the
brokers so platform teams can inspect client health without instrumenting every app.

> [!NOTE]
> `producer.poll(timeout)` returns as soon as it serves **one** queued event (a delivery
> report or a stats callback), not when `timeout` elapses. Calling `poll(0.4)` in a loop
> while traffic is flowing does not pause for 0.4 s — use a wall-clock deadline around
> short `poll()` calls when you want a timed window.

## Common traps

- **Treating `rtt.avg` as milliseconds.** librdkafka reports `rtt` in microseconds. A
  value of `3300` is `3.3 ms`, not 3.3 seconds — forgetting to divide by 1,000 makes a
  healthy cluster look catastrophically slow.
- **Averaging across every entry in `brokers`.** Including bootstrap entries
  (`nodeid == -1`) or quiet windows (`cnt == 0`) mixes zeros into the average and hides
  real broker latency spikes.
- **Never polling after the final `flush()`.** Because statistics fire on a timer, a
  program that exits the instant `flush()` finishes may miss the final snapshot showing
  `msg_cnt == 0` and the complete `txmsgs` total.

## Try it

The starter sends 20,000 orders in ten bursts of 2,000 every 0.4 s, with
`statistics.interval.ms` set to 500 ms. Implement `on_stats` to:

1. Forward the raw JSON string to `kafkalab.report_stats`.
2. Parse the snapshot, extract `msg_cnt`, `txmsgs`, and the active-broker average RTT in
   milliseconds (use `0.0` when no active broker had samples in that window).
3. Print `stats: queue=<msg_cnt> rtt_ms=<ms> sent=<txmsgs>` on each callback, and record
   non-zero sample averages in `rtts` for the final summary line.

### What to look for

Roughly ten `stats:` lines as `sent` climbs in steps of 2,000–4,000 up to `20000`,
followed by a couple of quiet-window reports with `rtt_ms=0.00` after the last delivery
completes. On this lab, `queue` stays at `0` between bursts and the overall average RTT
lands in the low single-digit milliseconds.
