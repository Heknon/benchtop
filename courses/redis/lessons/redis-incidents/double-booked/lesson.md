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
- Two orders for one seat means two checkouts both believed they owned it. Compare how long a `hold:` key lives (`PTTL`) against how long a checkout takes now.
- In Explore, inspect `gigtix_checkout_duration_seconds` as a tail percentile (not an average), and line it up with `gigtix_holds_lock_lost_total`.
- Trace the checkout sequence—hold, charge, write `sold:`, release. What protects the `sold:` write if the hold key has already expired while payment is still running?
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
      `holds` acquires a seat with `SET hold:<event>:<seat> <order> NX PX 5000`, a
      5-second lease. When the payment provider slows to roughly 6 seconds, the hold
      expires while the first checkout is still waiting for the charge to return. A
      second checkout's `SET NX` then succeeds on the same seat, both buyers are
      charged, and both write `sold:` and an order. In production you confirm this
      by comparing `PTTL hold:<event>:<seat>` (capped at 5000 ms) against tail
      `gigtix_checkout_duration_seconds` (crossing above 5 s) right as
      `gigtix_holds_lock_lost_total` starts climbing. The slow provider is only the
      trigger; the real flaw is relying on a fixed-TTL lock that can expire mid-work
      without re-verifying ownership at the final write.
  - id: mechanism
    prompt: The first checkout's release uses a compare-and-delete script, which refuses to delete a hold it no longer owns. Why doesn't that prevent the double sale?
    options:
    - {id: late, label: "It runs after the sale is written; it only stops deleting the other buyer's hold, not the sale"}
    - {id: script, label: "Scripts are not atomic under load, so the compare and the delete interleave with the second buyer"}
    - {id: token, label: "Both checkouts use the same owner token, so the script deletes the second buyer's hold"}
    - {id: replica, label: "The script runs on the replica, which has not seen the second buyer's hold yet"}
    answer: late
    explanation: >-
      A compare-and-delete Lua script with a unique owner token makes lock *release*
      safe—you never accidentally delete another buyer's hold—but it runs after the
      charge and `sold:` write have already completed, so it only detects the lost
      lock too late (incrementing `gigtix_holds_lock_lost_total`). To prevent double
      sales permanently, protect the final write itself: attach a monotonic fencing
      token to each hold and have the store reject stale tokens, or make the sale
      atomic (`SET sold:<event>:<seat> <order> NX`, or one Lua script that verifies
      the hold token and writes `sold:` together). Also extend the hold while
      payment is in flight or abort the payment before the lease expires.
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
    explanation: >-
      At the 99th percentile, checkouts now take 6 to 10 seconds—past the 5-second
      hold TTL. Every slow checkout outlives its lock, and whenever a second buyer
      picks the same front-row seat during that gap, both sales go through.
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

In normal operation, a checkout first acquires a temporary seat lock in Redis
(`hold:<event>:<seat>`), then charges the customer through the external payment
provider, records the sale under `sold:<event>:<seat>`, appends the order to
the `orders` stream, and finally releases the hold with a compare-and-delete
Lua script. Front-row seats for the headliner (`e1`) draw the heaviest
competition between concurrent buyers.

## How to investigate

- **Track checkout latency and lost holds**: Open the *gigtix* dashboard in
  **Grafana** to compare checkout outcomes against `gigtix_holds_lock_lost_total`
  (holds that were no longer owned when checkout finished). In **Explore**,
  query `gigtix_checkout_duration_seconds` as percentiles (`histogram_quantile`)
  rather than an average—slow tail requests are where races happen.
- **Compare hold lifetimes against checkout time**: In the console, `SCAN 0
  MATCH hold:e1:* COUNT 1000` lists active holds and `PTTL hold:e1:<seat>`
  shows their remaining lifetime in milliseconds. Comparing the hold's initial
  TTL with the tail checkout duration tells you whether a hold can outlast a
  slow charge.
- **Inspect recorded sales and orders**: `GET sold:e1:A1` and `XREVRANGE orders
  + - COUNT 10` show what is written to Redis when checkouts complete, letting
  you verify whether duplicate orders exist for the same seat.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** double sales began, **what** lets a second buyer claim an
   in-progress seat, and **why** the compare-and-delete release script does not
   stop it.
3. Prove your finding with a MetricsQL query in **Explore**.
