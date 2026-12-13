---
title: Confirmations that never arrive
summary: Some customers never get their confirmation email, though their orders show as paid. The mail provider says it never got the requests.
kind: incident
minutes: 12
stage: capstone
concepts: [consumer-groups]
assumes: [Entries nobody finishes]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - XINFO GROUPS orders
  - XINFO CONSUMERS orders mailer
  - XPENDING orders mailer
  - XREVRANGE orders + - COUNT 5
  - XLEN orders
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      mailer: {crash: true}
hints:
- Compare the rate of `gigtix_bookings_total` with `gigtix_mailer_sent_total` over the same window to see when confirmations began falling short.
- In the console, run `XINFO GROUPS orders` and `XINFO CONSUMERS orders mailer`. Compare group `lag` with `pending`—who owns the pending entries, and how long have those consumers been idle?
- A consumer reading with `XREADGROUP ... >` only receives entries never delivered to the group before. What happens to an entry whose consumer disappears before acknowledging it?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did confirmations start going missing? (to the minute)
    tolerance_s: 60
    hint: Look at confirmations sent against orders booked, or at the `mailer` group's pending entries.
  - id: cause
    prompt: Why do some customers never get a confirmation?
    options:
    - {id: pending, label: "A mailer worker keeps dying after reading orders; what it read stays pending and nobody takes it over"}
    - {id: provider, label: "The mail provider drops some requests, and mailer acknowledges an order before the send completes"}
    - {id: trimmed, label: "`orders` is trimmed to a maximum length, and entries are removed before mailer reads them"}
    - {id: lag, label: "mailer reads slower than orders arrive, so the newest orders wait at the end of the stream"}
    answer: pending
    explanation: >-
      One of the two mailer workers crashes after reading entries and before calling
      `XACK`. Each time the supervisor restarts it, the replacement joins under a
      new consumer name (just as a restarted pod gets a new hostname), leaving the
      crashed consumer behind in the group with its unacknowledged entries stuck in
      the pending entries list (PEL). In production you confirm this with `XINFO
      GROUPS orders` (`lag: 0` while `pending` and `consumers` climb steadily) and
      `XINFO CONSUMERS orders mailer` (many idle consumers each holding unacked
      entries). The permanent fix is to add an `XAUTOCLAIM` recovery loop for idle
      pending entries, fix the crash, and prune dead consumers with `XGROUP
      DELCONSUMER`.
  - id: mechanism
    prompt: Why are those entries never sent, even though another worker is healthy?
    options:
    - {id: gt, label: "Reading with `>` returns only never-delivered entries; a pending entry needs XCLAIM or XAUTOCLAIM to move"}
    - {id: ack, label: "The entries were acknowledged by the crashed worker, so the group regards them as done"}
    - {id: owner, label: "A pending entry is locked to its consumer until its idle time passes the stream's timeout"}
    - {id: deleted, label: "XREADGROUP deletes entries from the stream once delivered, so only the crashed worker had them"}
    answer: gt
    explanation: >-
      A Redis consumer group tracks two separate states: the group's
      `last-delivered-id` and each consumer's Pending Entries List (PEL). Calling
      `XREADGROUP ... >` only advances `last-delivered-id` and never looks back at
      the PEL; Redis never automatically expires or reassigns pending entries, no
      matter how long a consumer has been idle. You confirm this with `XPENDING
      orders mailer`, which shows idle times growing without bound while the healthy
      worker keeps processing new orders. Permanent fix: run a periodic `XAUTOCLAIM`
      loop in every worker to reclaim entries idle longer than a send timeout (and
      keep email sends idempotent in case a slow worker finishes late). On call,
      claim the stranded entries to a live worker, verify delivery, and delete the
      dead consumers.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows the share of booked orders that got a confirmation over the last 5 minutes (1 means every one).
    must_include: [gigtix_mailer_sent_total, gigtix_bookings_total]
    must_match:
    - {pattern: "(rate|increase)\\(.*(rate|increase)\\(", message: "Both are counters that hold everything since gigtix started; their ratio stays close to 1 whatever happened today. Divide the `rate` (or `increase`) of each over the same window."}
    expect:
      value: {gt: 0.3, lt: 0.96}
    hint: "Divide the rate of confirmations sent by the rate of bookings, both over 5 minutes."
    placeholder: sum(rate(gigtix_mailer_sent_total[5m])) / sum(rate(...))
    explanation: >-
      Since the fault started, roughly one in ten booked orders never gets a
      confirmation—those entries stay stranded in the `mailer` group's pending
      entries list. Dividing `rate()` or `increase()` over a 5-minute window
      isolates the live drop instead of letting pre-incident totals hide it.
sources:
- "target/redis/src/t_stream.c#xpendingCommand"
- "scenarios/gigtix/app.py#mailer_worker"
- "scenarios/gigtix/app.py#mailer_supervisor"
- "metric:gigtix_mailer_sent_total"
- "metric:redis_stream_pending"
---

**#support, 14:05**: *"Several customers say they never got a confirmation
email. Their orders show as paid and their seats are booked. The mail provider
says they never received those requests. Did the provider start dropping mail?
Also, the mailer was moved to a new cluster last week."*

In normal operation, every paid order is appended to the `orders` Redis stream.
The `mailer` service reads `orders` through a consumer group named `mailer`
with two workers: each worker pulls new entries with `XREADGROUP ... >`, sends
the confirmation email through the mail provider, and then calls `XACK` to mark
the entry finished.

## How to investigate

- **Measure the gap between bookings and emails**: Open the *gigtix* dashboard
  in **Grafana** to compare bookings (`gigtix_bookings_total`), confirmations
  sent (`gigtix_mailer_sent_total`), and pending entries. In **Explore**, pair
  those rates with `redis_stream_pending` and `redis_stream_group_consumers` to
  see whether work is accumulating inside Redis or disappearing downstream.
- **Check consumer group lag vs. pending**: In the console, `XINFO GROUPS
  orders` reports both `lag` (undelivered entries waiting at the tail) and
  `pending` (entries delivered to a consumer but not yet acknowledged), along
  with the consumer count.
- **Find who holds unfinished work**: `XPENDING orders mailer` and `XINFO
  CONSUMERS orders mailer` show each consumer's pending count and how long it
  has been idle. `XLEN orders` and `XREVRANGE orders + - COUNT 5` verify
  whether entries are still present in the stream rather than trimmed away.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** confirmations started going missing, **why** they are not
   sent, and **why** the healthy worker never picks them up.
3. Prove your finding with a MetricsQL query in **Explore**.
