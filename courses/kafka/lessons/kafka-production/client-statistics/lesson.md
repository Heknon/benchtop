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

The order service's producer is "slow" according to a dashboard, and nobody can say
whether the time goes to the network, to the brokers, or to records waiting in the
client. The client knows: librdkafka keeps counters for every broker connection and every
partition, and hands them out on request.

## Statistics from librdkafka

Set `statistics.interval.ms` and a `stats_cb`, and every interval librdkafka calls the
callback with one JSON document. Like delivery reports, the callback runs inside `poll()`
or `flush()`, so a client that never polls never sees one. Three fields answer the
dashboard's question:

- `msg_cnt`: records in the client's queue, produced but not yet delivered. A queue that
  grows means the brokers, or the network, cannot keep up.
- `txmsgs`: records sent to brokers since the client started.
- `brokers.<name>.rtt`: round-trip time of requests to that broker over the last
  interval, in microseconds, as `min`, `max`, `avg`, `p99` and `cnt` (samples). Entries
  with `nodeid` -1 are bootstrap connections; a window with `cnt` 0 had no requests.

```python
def on_stats(stats_json):
    kafkalab.report_stats(stats_json)
    s = json.loads(stats_json)
    live = [b["rtt"]["avg"] / 1000 for b in s["brokers"].values()
            if b["nodeid"] >= 0 and b["rtt"]["cnt"] > 0]
    ...

producer = Producer(kafkalab.client_config(statistics_interval_ms=500, stats_cb=on_stats))
```

`kafkalab.report_stats` forwards the document to the lab, which keeps the last one per
client; in production you would send the same numbers to your metrics system.

Java clients expose the same kind of numbers through JMX. Since Kafka 3.7 a client can also
push them to the brokers (`enable.metrics.push`, on by default) when an operator has
created a subscription with `kafka-client-metrics.sh`, so the cluster side sees client
metrics without access to each application.

## Common traps

- Printing `rtt.avg` as milliseconds. It is microseconds: 3300 means 3.3 ms.
- Averaging over every entry in `brokers`. Bootstrap entries and idle windows report 0
  and pull the average down.
- Waiting on `poll(0.4)` as a timer. It returns as soon as it has served one callback, so
  a loop of them barely waits at all while deliveries are flowing.

## Try it

The producer sends 20,000 orders in bursts of 2,000 every 0.4 s, with statistics every
500 ms. Fill in `on_stats`: forward each report to the lab, print one `stats:` line per
report, and keep the round-trip times for the average printed at the end.

### What to look for

About ten `stats:` lines, `sent` climbing by 2,000 to 4,000 per report up to 20000, then
a few reports with `rtt_ms=0.00` after the last delivery (no requests in that window).
The queue read 0 at every report here: each burst was delivered within 0.4 s. The average
round trip came out at 3.32 ms.
