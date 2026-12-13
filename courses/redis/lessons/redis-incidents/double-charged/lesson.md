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
- Compare `XLEN payments` with `XLEN orders`, then inspect recent entries with `XREVRANGE payments + - COUNT 20`. Do duplicate order IDs appear in `payments`, in `orders`, or both?
- On the dashboard and in Explore, watch how each service's Redis client reacts when a reply is late—not just the errors it surfaces.
- A client that times out waiting for a reply does not know whether Redis ran the command. What does it do next, and is that safe for an `XADD`?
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
      Every 4 to 9 seconds, a ~700 ms stall delays the reply to one of `checkout`'s
      `XADD payments` calls. Because `checkout`'s client uses a 0.5 s socket timeout
      with redis-py's automatic retry policy (3 retries on timeouts and connection
      errors), it abandons the read and sends `XADD payments` again. The first `XADD`
      had already executed on Redis, so the stream records two captures with the same
      order ID while `orders` stays clean. In production you confirm this by
      matching duplicate order IDs in `XREVRANGE payments + - COUNT 20` and the gap
      between `XLEN payments` and `XLEN orders` against `gigtix_redis_retries_total`
      for `checkout`. Fix it by making captures idempotent before retrying and
      aligning socket timeouts with expected latency.
  - id: mechanism
    prompt: Why did a late reply turn into a second capture instead of an error?
    options:
    - {id: late, label: "The XADD had run; only its reply was late. The client's default retry sent it again"}
    - {id: lost, label: "The XADD was lost in the stall, and the retry plus the provider's resend made two"}
    - {id: pipeline, label: "checkout pipelines its writes, and a failed pipeline is replayed in full"}
    - {id: failover, label: "The stall caused a failover, and both primaries kept a copy of the write"}
    answer: late
    explanation: >-
      A client timeout is ambiguous: the command may never have reached Redis, may
      still be running, or may have already committed with only its reply delayed.
      Automatic retries are safe only for idempotent operations (`GET`, `SET`,
      `SADD`); `XADD payments * ...` generates a fresh stream ID every time, so
      retrying it duplicates the capture. Permanent fixes: guard the capture with an
      idempotency key (claim `capture:<order>` with `SET NX`, or check and `XADD`
      atomically in a single Lua script), disable automatic retries on non-idempotent
      writes, and size socket timeouts above expected transient stalls. On call, scan
      `payments` for duplicate order IDs and refund the extra captures.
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
    explanation: >-
      Only `checkout` is retrying commands—a few times per minute, each on a
      timed-out `XADD payments`. Because `XADD *` is not idempotent, every retry
      risks appending a duplicate capture for a charge that already landed.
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

In normal operation, each paid checkout appends one capture entry to the
`payments` stream (`XADD payments * ...`) and one booking entry to the `orders`
stream. Billing charges the customer once per entry in `payments`, so `XLEN
payments` and `XLEN orders` should grow at the same pace, with every order ID
appearing once.

## How to investigate

- **Compare the payment and order streams**: In the console, check `XLEN
  payments` against `XLEN orders` and inspect recent captures with `XREVRANGE
  payments + - COUNT 20`. Checking whether duplicate order IDs appear only in
  `payments` or in both streams narrows down whether the duplicate starts at the
  client UI or inside checkout's writes.
- **Inspect service-side Redis client behavior**: Open the *gigtix* dashboard
  in **Grafana** to review checkout outcomes and how each service's Redis client
  behaves during blips. In **Explore**, query `gigtix_*` counters alongside
  `redis_*` server metrics—look beyond final errors to see how clients handle
  slow replies.
- **Check Redis's own view**: In the console, `SLOWLOG GET 10` shows whether
  Redis itself spent long executing commands, and `CLIENT LIST` lists the
  connected services (`gigtix-checkout`, `gigtix-web`, ...).

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** double charges began, **what** writes the second capture,
   and **why** a blip turns into a duplicate charge instead of an error.
3. Prove your finding with a MetricsQL query in **Explore**.
