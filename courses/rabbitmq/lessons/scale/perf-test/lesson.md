---
title: Benchmarking with PerfTest
summary: Measure what your cluster can do with RabbitMQ's own load generator, with the parameters that matter.
kind: task
minutes: 10
concepts: [perf-test]
assumes: []
sources:
- "cmd:docker run pivotalrabbitmq/perf-test"
workspace:
  type: vhost
console:
  examples:
  - perf-test -x 1 -y 1 -z 15
  - perf-test --help
checks:
- id: ran
  type: console
  title: You ran PerfTest to the end
  regex: "^perf-test\\b"
  output_regex: "receiving rate avg"
  hint: "A run prints `sending rate avg` and `receiving rate avg` at the end. Keep it under 60 s with `-z`."
- id: shape
  type: console
  title: "Two producers and two consumers (`-x 2 -y 2`)"
  regex: "^perf-test\\b(?=.*(-x|--producers)\\s+2\\b)(?=.*(-y|--consumers)\\s+2\\b)"
  output_regex: "receiving rate avg"
- id: size
  type: console
  title: "1 KB persistent messages (`-s 1000 -f persistent`)"
  regex: "^perf-test\\b(?=.*(-s|--size)\\s+1000\\b)(?=.*(-f|--flag)\\s+persistent\\b)"
  output_regex: "receiving rate avg"
  hint: "Real traffic is persistent. A benchmark of 12-byte transient messages measures something your production cluster never does."
- id: confirms
  type: console
  title: "Publisher confirms with a window (`-c 100` or similar)"
  regex: "^perf-test\\b(?=.*(-c|--confirm)\\s+[0-9]+)"
  output_regex: "receiving rate avg"
  hint: "`-c N` publishes with confirms, at most N unconfirmed at a time: the way a safe publisher works."
- id: queue
  type: console
  title: Into a named, durable queue
  regex: "^perf-test\\b(?=.*(-u|--queue)\\s+\\S+)(?=.*(-ad|--auto-delete)\\s+false)"
  output_regex: "receiving rate avg"
  hint: "`-u bench -ad false` uses a durable queue named `bench` instead of a throwaway server-named one."
hints:
- "Start small: `perf-test -x 1 -y 1 -z 15`, then add flags one at a time and compare."
- "`-x` producers, `-y` consumers, `-s` size in bytes, `-f persistent`, `-c` confirm window, `-u` queue name, `-ad false` durable, `-z` seconds."
- "`perf-test -x 2 -y 2 -s 1000 -f persistent -c 100 -u bench -ad false -z 30`"
---

Before you tune a single setting, measure what your cluster actually does.
**PerfTest** is RabbitMQ's own load generator (`pivotalrabbitmq/perf-test`
on Docker Hub, or a standalone JAR). It opens real AMQP connections for
producers and consumers, sends payloads of the exact size and durability
you configure, and prints throughput and end-to-end latency every second.

## Why headline benchmarks mislead

You will often hear that "RabbitMQ does a million messages a second." That
number is real—for tiny 12-byte transient messages with no publisher
confirms, auto-ack consumers, and an auto-delete queue on dedicated
hardware. It tells you almost nothing about a production workload moving
50,000 msg/s of 2 KB persistent orders with publisher confirms and
replication.

Every reliability feature adds real work on the wire, in the Erlang VM, or
on disk. A PerfTest run is only useful when its flags mirror your actual
traffic:

| Flag | What it sets | Why it changes the numbers |
|---|---|---|
| `-x`, `-y` | Producers, consumers | Sets connection/channel concurrency |
| `-s N` | Body size in bytes | Drives network bandwidth and disk I/O (often 1–4 KB) |
| `-f persistent` | Delivery mode 2 | Forces durable disk writes instead of RAM-only routing |
| `-c N` | Confirm window | Tracks up to *N* in-flight confirms per producer |
| `-q N` | Consumer prefetch | Bounds unacked deliveries in flight per consumer |
| `-u name -ad false` | Named durable queue | Uses a persistent queue instead of a throwaway one |
| `-r N` | Target publish rate | Tests steady-state latency at a target rate, not max saturation |
| `-z N` | Run duration (seconds) | Keeps runs bounded and comparable |

## Reading the output

Each second, PerfTest prints `sent`, `received`, `confirmed` rates, and
consumer latency percentiles (`min`/`median`/`75th`/`95th`/`99th`),
finishing with `sending rate avg` and `receiving rate avg`.

Watch the gap between **sending rate** and **receiving rate**. If
producers outrun consumers, messages pile up in the queue: throughput
looks high at first, while consumer latency climbs every second because
each message waits behind the growing backlog. A sustainable benchmark has
matching send and receive rates with flat latency.

## Try it

The console's `perf-test` command targets **your vhost** automatically
(the lab injects `--uri` for you). Start with a minimal baseline so you
can see the default, unthrottled rate:

```sh
perf-test -x 1 -y 1 -z 15
```

Then build up to a production-like shape and compare the averages as you
add each constraint:

1. Two producers and two consumers (`-x 2 -y 2`).
2. 1 KB persistent messages (`-s 1000 -f persistent`).
3. Publisher confirms with an in-flight window (`-c 100`).
4. A named, durable queue (`-u bench -ad false`).

Notice how much throughput drops once persistence and confirms enter the
picture—that gap is the real cost of durability.

> [!NOTE]
> This lab's three broker nodes share one host with everything else, so
> absolute numbers are lower and noisier than dedicated hardware. Run each
> configuration twice before drawing conclusions from a small difference.
