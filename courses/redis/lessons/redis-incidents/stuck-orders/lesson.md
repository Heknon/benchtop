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
- Compare how many orders are booked with how many confirmations are sent, over the same window.
- An entry a consumer has read but not acknowledged stays in the group's pending list. Who owns the pending entries, and are those consumers still alive?
- A consumer that reads with `>` only gets entries nobody has been given yet. What happens to an entry whose consumer went away?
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
      One of the two mailer workers crashes after each read. The supervisor restarts it
      under a new name (as a pod gets a new name), so each crash leaves a consumer behind
      with the entries it was given, read but never acknowledged. The surviving worker
      reads only new entries, and nothing claims old ones. The group's lag stays at 0:
      every entry was delivered; some were never finished.
  - id: mechanism
    prompt: Why are those entries never sent, even though another worker is healthy?
    options:
    - {id: gt, label: "Reading with `>` returns only never-delivered entries; a pending entry needs XCLAIM or XAUTOCLAIM to move"}
    - {id: ack, label: "The entries were acknowledged by the crashed worker, so the group regards them as done"}
    - {id: owner, label: "A pending entry is locked to its consumer until its idle time passes the stream's timeout"}
    - {id: deleted, label: "XREADGROUP deletes entries from the stream once delivered, so only the crashed worker had them"}
    answer: gt
    explanation: >-
      A consumer group tracks two things: the last delivered id, and each consumer's
      pending entries list (PEL). `XREADGROUP ... >` moves the delivered id forward and
      never looks back. A pending entry stays with its consumer forever, however idle,
      until someone runs `XCLAIM` or `XAUTOCLAIM` (a recovery loop in each worker that
      claims entries idle for longer than a send can take) or the owner reads its own
      history with id `0`. On call: claim the idle entries to a live worker, send them,
      and delete the dead consumers.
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
    explanation: Since the fault, a steady share of orders, roughly one in ten, is booked but never confirmed; their entries sit in the `mailer` group's pending list.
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

Every paid order is appended to the `orders` stream. The `mailer` service reads
it through a consumer group, `mailer`, with two workers. Each worker sends an
order's confirmation, then acknowledges the entry.

## How to investigate

- **Are confirmations keeping up with orders?** The *gigtix* dashboard in
  **Grafana** has bookings, mailer's sends and the group's pending entries.
  `gigtix_bookings_total` and `gigtix_mailer_sent_total` are counters you can
  query in **Explore**; `redis_stream_pending` and
  `redis_stream_group_consumers` describe the group.
- **What does the group look like?** In the console, `XINFO GROUPS orders`
  shows the group, `XPENDING orders mailer` its pending entries per consumer, and
  `XINFO CONSUMERS orders mailer` each consumer's pending count and how long it
  has been idle.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** confirmations started going missing, **why** and **why** the
   healthy worker doesn't pick them up.
3. Prove it with a MetricsQL query in **Explore**.
