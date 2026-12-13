---
title: Logged out every evening
summary: Customers say they get logged out while browsing, usually when traffic picks up. Login, the CDN and the trending widget all changed recently.
kind: incident
minutes: 12
stage: capstone
concepts: [maxmemory-eviction, memory-analysis]
assumes: [Choosing an eviction policy]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - INFO memory
  - INFO stats
  - INFO keyspace
  - CONFIG GET maxmemory*
  - SCAN 0 MATCH session:* COUNT 100
  - MEMORY USAGE page:e1
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      web: {eviction_allkeys: true}
hints:
- A logged-out visitor means `web` looked up a `session:<token>` key and got a miss. Sessions last 30 minutes and are renewed on every page view—what else can remove a key before its TTL runs out?
- In Explore, plot `redis_memory_used_bytes` against `redis_memory_max_bytes`, alongside the rates of `redis_evicted_keys_total` and `redis_expired_keys_total`, around the time session misses began.
- Check `CONFIG GET maxmemory*` and sample what is using memory with `SCAN` and `MEMORY USAGE`. Which keys may Redis remove once it hits its memory ceiling?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the change that led to the logouts happen? (to the minute)
    tolerance_s: 60
    hint: The logouts are a consequence. Look at Redis's memory and its settings shortly before they began.
  - id: cause
    prompt: What logs the customers out?
    options:
    - {id: evict, label: "Redis evicts session keys to make room, now that cached pages fill its memory"}
    - {id: ttl, label: "The login deploy writes sessions with a much shorter TTL, so they expire mid-visit"}
    - {id: cdn, label: "The new CDN rule strips the session cookie from cached pages, so visitors look new"}
    - {id: flush, label: "The trending widget flushes the session keys when it rebuilds the leaderboard"}
    answer: evict
    explanation: >-
      Two changes collided: `web` began caching rendered pages once per visitor
      without a size cap, and `maxmemory-policy` was set to `allkeys-lru`. Within a
      couple of minutes, `used_memory` hits the 48 MB `maxmemory` ceiling and Redis
      starts evicting least-recently-used keys of every kind—cached pages, customer
      profiles (which have no TTL and were safe before), and active sessions alike.
      In production you confirm this with `INFO memory` (`used_memory` pinned near
      `maxmemory`), `INFO stats` (`evicted_keys` climbing), `CONFIG GET
      maxmemory-policy`, and `MEMORY USAGE page:*` (~16 KB per-visitor entries).
      Reverting to `volatile-lru` is not enough because sessions carry a TTL and can
      still be evicted; the permanent fix is to isolate sessions in a dedicated Redis
      with `noeviction` (or a database) and keep the bounded page cache in its own
      instance.
  - id: mechanism
    prompt: Each visitor's session is renewed on every page view. Why are sessions evicted anyway?
    options:
    - {id: churn, label: "Pages are written so fast that a key idle for a minute or two is among the oldest, and LRU only weighs idle time"}
    - {id: largest, label: "Redis evicts the largest keys first, and a session with its renewals is larger than a page"}
    - {id: ttl, label: "allkeys-lru evicts the keys with the shortest remaining TTL first, which are the sessions"}
    - {id: fifo, label: "Redis evicts keys in the order they were written, and sessions were written before the pages"}
    answer: churn
    explanation: >-
      Redis uses approximated LRU: on each eviction it samples `maxmemory-samples`
      keys (5 by default) and drops the one idle longest. Because each per-visitor
      page is roughly 16 KB, a 48 MB instance holds only a minute or two of page
      churn, so keys idle for just two minutes are already among the oldest in
      memory. Any visitor who pauses to read an event page for two minutes has a
      session older than newly written pages, and Redis has no notion of which keys
      are critical. You can confirm the pressure via `INFO stats` (`evicted_keys`)
      and `OBJECT IDLETIME`. Under continuous write churn, recency only lowers a
      key's odds—the only durable fix is separating high-churn caches from state
      keys that must not be evicted.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows how many keys per second gigtix's Redis is evicting.
    must_include: [redis_evicted_keys_total]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`redis_evicted_keys_total` counts every eviction since the server started; take a `rate` over a window to get keys per second."}
    expect:
      value: {gt: 5}
    hint: "The exporter publishes INFO's `evicted_keys` as a counter per node. Take its rate."
    placeholder: sum(rate(...[2m]))
    explanation: >-
      After an initial burst of thousands when memory first hits the 48 MB limit,
      Redis evicts tens of keys per second continuously. Every evicted
      `session:<token>` key logs a browsing customer out on their next request.
      Taking `rate()` turns the cumulative counter into a live eviction velocity.
sources:
- "target/redis/src/evict.c#performEvictions"
- "scenarios/gigtix/app.py#render_page"
- "scenarios/gigtix/app.py#page_view"
- "metric:redis_evicted_keys_total"
- "metric:gigtix_web_session_misses_total"
- "metric:redis_memory_used_bytes"
---

**#support, 20:15**: *"Customers say they get logged out while browsing,
usually in the evening when traffic picks up. We shipped a login change on
Monday, the CDN team added a caching rule, and the trending widget went live
yesterday. Can someone find out which?"*

In normal operation, `web` authenticates each visitor via a session cookie that
points to `session:<token>` in Redis. Every session has a 30-minute TTL that is
renewed on each page view; if a request arrives with a cookie whose key is
missing, `web` logs the visitor out and increments `gigtix_web_session_misses_total`.
The same Redis instance also stores the page cache (`page:*`), customer
profiles (stored without a TTL), seat holds, the order streams, and the
trending leaderboard.

## How to investigate

- **Confirm the symptom and onset**: Open the *gigtix* dashboard in **Grafana**
  and watch `gigtix_web_session_misses_total` alongside page views and logins.
  The spike in session misses marks when customers began seeing logouts, though
  the underlying change may have landed slightly earlier.
- **Separate expiry, eviction, and key deletion**: In **Explore**, plot
  `redis_memory_used_bytes` against `redis_memory_max_bytes`, and compare the
  rates of `redis_expired_keys_total` (normal TTL expiry) versus
  `redis_evicted_keys_total` (forced removal under memory pressure). If sessions
  disappear without either counter rising, look for explicit deletes or cookie
  stripping.
- **Inspect Redis memory and configuration**: In the console, `INFO memory` and
  `CONFIG GET maxmemory*` show memory usage, the ceiling, and the eviction
  policy. `INFO stats` and `INFO keyspace` summarize key counts and lifetime
  removals; `SCAN 0 MATCH session:* COUNT 100` and `MEMORY USAGE <key>` let you
  inspect live keys and see what is consuming space.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes before
   something changes; the incident runs for 15 minutes.
2. Determine **when** the change started, **what** is logging customers out,
   and **why** recently renewed sessions are not protected.
3. Prove your finding with a MetricsQL query in **Explore**.
