---
title: Everything freezes for a moment
summary: Every minute or so the whole site freezes for a few seconds, every page at once. The network team sees nothing.
kind: incident
minutes: 12
stage: capstone
concepts: [big-keys, keys-vs-scan, slowlog-latency]
assumes: [Big keys]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - SLOWLOG GET 10
  - LATENCY LATEST
  - INFO commandstats
  - CLIENT LIST
  - DBSIZE
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      reports: {heavy: true, every_s: 60}
hints:
- Check whether one service is slow or every service spikes at the exact same moment on the dashboard, and line those spikes up with `redis_slowlog_length`.
- Run `SLOWLOG GET 10` in the console. Redis logs every command slower than 10 ms along with its arguments and the client name that sent it.
- Think about how Redis executes commands on its main thread. What happens to fast `GET` and `SET` calls from other services while one command walks the entire keyspace or a huge hash?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the freezes start? (to the minute)
    tolerance_s: 90
    hint: Look for the first spike in Redis command time across services, or the first new slow log entries.
  - id: cause
    prompt: What freezes the site?
    options:
    - {id: reports, label: "The admin report now runs KEYS over the whole keyspace and HGETALL on a 100,000-field hash"}
    - {id: network, label: "Packet loss between the services and Redis makes every client wait for retransmits"}
    - {id: eviction, label: "Redis reaches maxmemory every minute and blocks while it evicts keys"}
    - {id: fork, label: "Redis forks every minute to save a snapshot, and the fork pauses the server"}
    answer: reports
    explanation: >-
      The reworked `gigtix-reports` job runs every minute issuing `KEYS *` over
      roughly 160,000 keys and `HGETALL report:all-customers` on a 100,000-field
      hash. Each command spends tens of milliseconds on Redis's main thread and
      produces multi-megabyte replies that `gigtix-reports` must read and parse
      (stretching the report from ~1 second to ~6 seconds), while commands from
      every other service queue behind it. In production you confirm this
      immediately with `SLOWLOG GET 10` (naming `gigtix-reports`, `KEYS *`, and
      `HGETALL`) and `INFO commandstats` (high `usec_per_call` on `keys` and
      `hgetall`). Permanent fix: disable `KEYS` via ACLs, paginate with `SCAN` and
      `HSCAN`, maintain incremental counters instead of scanning, split giant
      hashes, or run analytics against a read replica.
  - id: mechanism
    prompt: Why does one client's command slow down every other client?
    options:
    - {id: single, label: "Redis runs commands one at a time; while a long one runs, every other command waits"}
    - {id: lock, label: "KEYS takes a lock on the keyspace that blocks writes, though reads carry on"}
    - {id: conns, label: "The report opens so many connections that the others cannot connect"}
    - {id: cpu, label: "The report's commands use every CPU core, and the other commands get none"}
    answer: single
    explanation: >-
      Redis executes commands sequentially on a single main thread. Any `O(N)`
      command over a large keyspace or big key monopolizes that thread until it
      finishes and writes its reply buffer; every other client's reads and writes
      wait in the queue regardless of how fast they normally are. You can confirm
      it is command execution rather than background snapshotting with `LATENCY
      LATEST` (`command` events rather than `fork`) and `SLOWLOG GET`. Keep hot-path
      Redis commands `O(1)` or bounded `O(log N)`, use `SCAN`/`HSCAN` with a modest
      `COUNT`, and isolate heavy reporting jobs from the primary.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows the 99th percentile time of web's Redis commands over the last 5 minutes, in seconds.
    must_include: [gigtix_redis_command_duration_seconds_bucket, web]
    must_match:
    - {pattern: "histogram_quantile\\(\\s*0?\\.99\\b", message: "Ask for the 99th percentile: `histogram_quantile(0.99, ...)`. A freeze of a few seconds a minute is in the tail, not the median."}
    - {pattern: "rate\\(|increase\\(", message: "The buckets are counters that hold every command since gigtix started. Take a `rate` of them over the window first."}
    expect:
      value: {gt: 0.1, lte: 10}
    hint: "`gigtix_redis_command_duration_seconds` is a histogram with a `service` label. Keep `service=\"web\"`, sum the bucket rates by `le` and take the 0.99 quantile."
    placeholder: histogram_quantile(0.99, sum by (le) (rate(...{service="web"}[5m])))
    explanation: >-
      Most of `web`'s Redis commands still finish in under a millisecond, so the
      median looks healthy. At each minute's report run, however, `web` queues
      behind the blocking commands and its 99th percentile jumps into hundreds of
      milliseconds—showing why tail latency is essential for catching periodic stalls.
sources:
- "target/redis/src/slowlog.c#slowlogPushEntryIfNeeded"
- "scenarios/gigtix/app.py#reports_job"
- "metric:gigtix_redis_command_duration_seconds"
- "metric:redis_slowlog_length"
---

**#ops, 16:10**: *"Every minute or so the whole site freezes for a few seconds:
pages, logins, checkouts, all at once, then it's fine. The network team sees no
packet loss. The trending widget got a new design yesterday, and the admin team
reworked their reports."*

In normal operation, every `gigtix` service (`gigtix-web`, `gigtix-holds`,
`gigtix-checkout`, `gigtix-reports`, and others) talks to the same Redis
primary over its own named client connection. Each service times every Redis
command it sends and records the latency in `gigtix_redis_command_duration_seconds`.

## How to investigate

- **Check blast radius and cadence**: Open the *gigtix* dashboard in **Grafana**
  and compare page latency alongside `gigtix_redis_command_duration_seconds`
  across services. Unrelated services spiking at the exact same second point to
  a shared bottleneck; check `redis_slowlog_length` in **Explore** at those
  same timestamps.
- **Inspect Redis's slow log**: In the console, `SLOWLOG GET 10` lists the
  slowest recent commands executed by Redis (by default anything over 10 ms),
  showing the duration, command arguments, and the client name that issued it.
- **Rule out forks, evictions, and connection limits**: `LATENCY LATEST`
  distinguishes command stalls from `fork` or eviction pauses; `INFO
  commandstats` shows average and total time per command type; `CLIENT LIST`
  identifies connected services; and `DBSIZE` reports total keyspace size.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** the freezes began, **what** is blocking Redis every
   minute, and **why** one client's work stalls every other service.
3. Prove your finding with a MetricsQL query in **Explore**.
