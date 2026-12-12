---
title: Charged twice during a blip
summary: A few customers a minute are charged twice for one order. The payment provider says it only charges what it is sent.
kind: incident
minutes: 12
stage: capstone
concepts: [timeouts-retries, idempotency]
assumes: [The retry that doubled a write]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - XREVRANGE payments + - COUNT 20
  - XLEN payments
  - XLEN orders
  - SLOWLOG GET 10
  - CLIENT LIST
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      checkout: {redis_stall: true}
hints:
- Two captures for one order means `checkout` appended twice, or something appended for it. Read the newest entries of `payments` and compare their order ids.
- Look at what each service's Redis client does when a reply is late, not only at the errors it raises.
- A client that gives up waiting does not know whether the server ran the command. What does it do next, and is that safe for an `XADD`?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the double charges start? (to the minute)
    tolerance_s: 60
    hint: Compare how fast `payments` grows with how fast orders are taken, or look at the services' Redis clients on the dashboard.
  - id: cause
    prompt: What writes the second capture for an order?
    options:
    - {id: retry, label: "checkout's Redis client sends `XADD payments` again after a timeout, though Redis had appended it"}
    - {id: provider, label: "The payment provider confirms some charges twice, and checkout records each confirmation"}
    - {id: doubletap, label: "Customers press Pay twice, and checkout does not reject a second request for one order"}
    - {id: replica, label: "The replica replays `XADD payments` to the primary after a short loss of its link"}
    answer: retry
    explanation: >-
      Now and then the primary is slow to answer one of checkout's `XADD payments`
      (about 700 ms, every 4 to 9 seconds). checkout's client has a 0.5 s socket
      timeout and redis-py's retry policy (3 retries on timeouts and connection
      errors), so it gives up on the reply and sends the command again. The first
      `XADD` had already run, so the stream gets two captures with the same order id.
      Nothing in `orders` doubles: only the command that was retried.
  - id: mechanism
    prompt: Why did a late reply turn into a second capture instead of an error?
    options:
    - {id: late, label: "The XADD had run; only its reply was late. The client's default retry sent it again"}
    - {id: lost, label: "The XADD was lost in the stall, and the retry plus the provider's resend made two"}
    - {id: pipeline, label: "checkout pipelines its writes, and a failed pipeline is replayed in full"}
    - {id: failover, label: "The stall caused a failover, and both primaries kept a copy of the write"}
    answer: late
    explanation: >-
      A timeout tells the client nothing about the server: the command may not have
      arrived, may be running, or may have finished with its reply in flight. A retry
      is safe only for idempotent commands. `XADD` with an automatic id appends a new
      entry every time, so the retry doubles it. Fixes: make the write idempotent (claim
      `capture:<order>` with `SET NX` first, or do the check and the `XADD` in one Lua
      script), don't retry non-idempotent writes, or give the client a timeout longer
      than the stalls you expect. On call: list the duplicate order ids in `payments`
      and refund them.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows, one series per service, how many Redis commands each service's client had to send again over the last 5 minutes.
    must_include: [gigtix_redis_retries_total]
    must_match:
    - {pattern: "increase\\(|rate\\(", message: "`gigtix_redis_retries_total` is a counter that only goes up, and it holds every retry since gigtix started. Take an `increase` (or a `rate`) over the window."}
    expect:
      value: {gte: 3}
      top: {service: checkout}
    hint: "The counter has `service` and `error` labels. Sum its increase over 5 minutes by service."
    placeholder: sum by (service) (...)
    explanation: Only `checkout` retries, a few times a minute, each time on a timed-out `XADD payments`. Each retry is a capture that may already have been written.
sources:
- "target/redis-py/redis/retry.py#Retry"
- "scenarios/gigtix/app.py#checkout"
- "scenarios/gigtix/app.py#CountingRetry"
- "metric:gigtix_redis_retries_total"
- "metric:redis_stream_length"
---

**#payments, 09:40**: *"Finance found customers charged twice for a single
order, a few every minute this morning. The provider says they only capture what
we send them. Mobile shipped a new Pay button yesterday, and someone saw Redis
replies 'blip' on a dashboard. Can someone look?"*

Each order should produce one entry in the `payments` stream (a capture) and one
in `orders`. The provider charges once per capture.

## How to investigate

- **What does the ledger hold?** In the console, `XREVRANGE payments + - COUNT 20`
  shows the newest captures with their order ids. `XLEN payments` and
  `XLEN orders` count both streams.
- **What do the services see?** The *gigtix* dashboard in **Grafana** shows
  traffic, checkouts by result and how each service's Redis client is doing.
  **Explore** lets you query `gigtix_*` (the services' own counters) and
  `redis_*` (Redis's INFO, per node) yourself.
- **What does Redis see?** `SLOWLOG GET 10` and `CLIENT LIST` show slow commands
  and the connected clients, each named after its service (`gigtix-checkout`, ...).

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** the double charges started, **what** writes the second capture
   and **why** it happens.
3. Prove it with a MetricsQL query in **Explore**.
