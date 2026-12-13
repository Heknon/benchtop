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
- Is one service slow, or every service at the same moment? Compare their Redis command times on the dashboard.
- Redis records every command slower than 10 ms in its slow log, with the client that sent it.
- How much work does one command do when it walks a whole keyspace, or a hash with a hundred thousand fields? What do the other clients do meanwhile?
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
      Since the change the reports job runs every minute with `KEYS *` (about 160,000
      keys) and `HGETALL report:all-customers` (100,000 fields). The slow log shows both,
      sent by `gigtix-reports`, at tens of milliseconds of server time each, and their
      replies are megabytes that gigtix then has to read and parse: the report takes
      about 6 seconds instead of 1. Commands from every other service queue behind
      that work, so every page freezes at once.
  - id: mechanism
    prompt: Why does one client's command slow down every other client?
    options:
    - {id: single, label: "Redis runs commands one at a time; while a long one runs, every other command waits"}
    - {id: lock, label: "KEYS takes a lock on the keyspace that blocks writes, though reads carry on"}
    - {id: conns, label: "The report opens so many connections that the others cannot connect"}
    - {id: cpu, label: "The report's commands use every CPU core, and the other commands get none"}
    answer: single
    explanation: >-
      Redis executes commands on one thread. An O(n) command over a big keyspace or a
      big key holds that thread until it finishes, and its reply has to be written out
      too; meanwhile every other command, read or write, waits. Use `SCAN` (and `HSCAN`)
      with a `COUNT`, which do a bounded amount of work per call, keep counts in a
      counter instead of walking keys, and split huge hashes. The slow log is where to
      look first: `SLOWLOG GET` names the command, its arguments and the client.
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
    explanation: Most of web's commands still take under a millisecond, but at each report run they wait behind it, and the slowest 1% take hundreds of milliseconds.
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

Every gigtix service talks to the same Redis primary through its own client
(`gigtix-web`, `gigtix-holds`, `gigtix-checkout`, ...), and each times every
command it sends.

## How to investigate

- **Who is slow, and when?** The *gigtix* dashboard in **Grafana** shows page
  time and Redis command time per service.
  `gigtix_redis_command_duration_seconds` is a histogram per service that you can
  query in **Explore**; `redis_slowlog_length` counts slow log entries.
- **What is Redis doing?** In the console, `SLOWLOG GET 10` lists the slowest
  recent commands with their client; `LATENCY LATEST`, `INFO commandstats` and
  `CLIENT LIST` show more.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** the freezes started, **what** causes them and **why** one job
   slows everyone.
3. Prove it with a MetricsQL query in **Explore**.
