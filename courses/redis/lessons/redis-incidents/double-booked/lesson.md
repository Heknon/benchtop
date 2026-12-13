---
title: Two people, one seat
summary: Two customers were sold the same seat, and it keeps happening. Payments are slow this evening too.
kind: incident
minutes: 12
stage: capstone
concepts: [distributed-locks, fencing-tokens]
assumes: [When the lock expires mid-work]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - SCAN 0 MATCH hold:e1:* COUNT 1000
  - PTTL hold:e1:A1
  - GET sold:e1:A1
  - XREVRANGE orders + - COUNT 10
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      checkout: {payment_slow_ms: 6000}
hints:
- Two orders for one seat means two checkouts both believed they held it. How long does a hold last, and how long does a checkout take now?
- Look at the hold keys' TTL in the console, and at checkout's duration as a distribution, not an average.
- What protects the seat once the hold key has expired, while its first buyer is still paying?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did seats start being sold twice? (to the minute)
    tolerance_s: 60
    hint: Look at checkout's duration, or at the holds lost before their checkout finished, on the dashboard.
  - id: cause
    prompt: What lets a second customer buy a seat that is already being bought?
    options:
    - {id: ttl, label: "A checkout now takes longer than the 5 s hold, so the hold expires and a second buyer takes it"}
    - {id: provider, label: "The payment provider confirms slow charges twice, and the retry books the seat again"}
    - {id: nx, label: "holds writes the hold without NX, so a second SET replaces the first buyer's hold"}
    - {id: replica, label: "holds reads the hold from a replica that lags behind, so the seat looks free"}
    answer: ttl
    explanation: >-
      holds takes a seat with `SET hold:<event>:<seat> <order> NX PX 5000`. With the
      payment provider at about 6 seconds, the hold expires while its checkout is still
      waiting for the charge. Another checkout's `SET NX` then succeeds on the same seat,
      both charge, and both write `sold:` and an order. The slow provider is the trigger;
      the design flaw is a lock whose TTL is shorter than the work it protects, with
      nothing checked at the end.
  - id: mechanism
    prompt: The first checkout's release uses a compare-and-delete script, which refuses to delete a hold it no longer owns. Why doesn't that prevent the double sale?
    options:
    - {id: late, label: "It runs after the sale is written; it only stops deleting the other buyer's hold, not the sale"}
    - {id: script, label: "Scripts are not atomic under load, so the compare and the delete interleave with the second buyer"}
    - {id: token, label: "Both checkouts use the same owner token, so the script deletes the second buyer's hold"}
    - {id: replica, label: "The script runs on the replica, which has not seen the second buyer's hold yet"}
    answer: late
    explanation: >-
      An owner token makes the release safe: you never delete someone else's lock. It
      does nothing for the work done after your lock expired. To make that safe, the
      write itself must be checked: a fencing token (an increasing number handed out
      with each hold, which the sale must carry and the store rejects if a newer one
      was seen), or a final atomic check that the hold is still yours as part of the
      sale (`sold:` written with `SET NX`, or in one script with the hold check). And
      a hold must outlast the slowest checkout, or be extended while the charge runs.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows checkout's 99th percentile duration over the last 5 minutes, in seconds.
    must_include: [gigtix_checkout_duration_seconds_bucket]
    must_match:
    - {pattern: "histogram_quantile\\(\\s*0?\\.99\\b", message: "Ask for the 99th percentile: `histogram_quantile(0.99, ...)`."}
    - {pattern: "rate\\(|increase\\(", message: "The buckets are counters that hold every checkout since gigtix started. Take a `rate` of them over the window first."}
    expect:
      value: {gt: 5, lte: 10}
    hint: "`gigtix_checkout_duration_seconds` is a histogram. Sum the rate of its buckets by `le` and take the 0.99 quantile."
    placeholder: histogram_quantile(0.99, sum by (le) (rate(...[5m])))
    explanation: Checkouts now take 6 to 10 seconds at the tail, longer than the 5-second hold. Every slow checkout outlives its hold, and a few a minute meet a second buyer on the same seat.
sources:
- "target/redis-py/redis/lock.py#Lock"
- "scenarios/gigtix/app.py#checkout"
- "scenarios/gigtix/app.py#RELEASE"
- "metric:gigtix_checkout_duration_seconds"
- "metric:gigtix_holds_lock_lost_total"
---

**#tickets, 19:20**: *"Two customers turned up with tickets for the same seat
on Friday's show, and the box office has more reports tonight. Payments have
been slow all evening. Is the provider charging people for seats they didn't
get? Did the new seat map ship today?"*

A checkout first holds a seat (a `hold:<event>:<seat>` key), then charges the
customer through the payment provider, writes the sale (`sold:<event>:<seat>`)
and the order, and releases its hold. The front rows of the headliner (`e1`)
are where most buyers compete.

## How to investigate

- **How long does a checkout take?** The *gigtix* dashboard in **Grafana**
  shows checkouts by result and the holds lost before their checkout finished.
  `gigtix_checkout_duration_seconds` is a histogram you can query in **Explore**.
- **What do the holds look like?** In the console, `SCAN 0 MATCH hold:e1:* COUNT
  1000` lists the current holds, `PTTL` shows how long each has left and `GET
  sold:e1:A1` who bought a seat.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** seats started being sold twice, **what** lets the second buyer
   in and **why** the release script doesn't stop it.
3. Prove it with a MetricsQL query in **Explore**.
