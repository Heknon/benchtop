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
- A logged-out visitor is a session key that was there and is gone. Sessions last 30 minutes and are renewed on every page. What else removes a key?
- Plot Redis's memory used against its limit, and the keys it removes per second, around the time the logouts began.
- Which keys may Redis remove when it reaches maxmemory? Check the setting, and what the cache now writes.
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
      Two things changed together: web now caches its main page once per visitor,
      without the cache's size cap, and `maxmemory-policy` is `allkeys-lru`. Memory
      climbs to maxmemory (48 MB) within a couple of minutes; from then on Redis
      evicts least recently used keys of any kind: cached pages, customer profiles
      (which have no TTL and were safe before) and sessions alike. A visitor whose
      session was evicted is logged out on their next page. Setting the policy back
      is not enough, since sessions have a TTL and `volatile-lru` can evict them too.
      Keep sessions where nothing is evicted (their own Redis with `noeviction`, or a
      database), and give the cache a bounded size, in an instance of its own.
  - id: mechanism
    prompt: Each visitor's session is renewed on every page view. Why are sessions evicted anyway?
    options:
    - {id: churn, label: "Pages are written so fast that a key idle for a minute or two is among the oldest, and LRU only weighs idle time"}
    - {id: largest, label: "Redis evicts the largest keys first, and a session with its renewals is larger than a page"}
    - {id: ttl, label: "allkeys-lru evicts the keys with the shortest remaining TTL first, which are the sessions"}
    - {id: fifo, label: "Redis evicts keys in the order they were written, and sessions were written before the pages"}
    answer: churn
    explanation: >-
      LRU chooses by idle time, approximately: on each eviction Redis samples
      `maxmemory-samples` keys (5 by default) and evicts the one idle longest. Each
      per-visitor page is about 16 KB, so 48 MB holds only a minute or two of them, and
      the keys being evicted are a minute or two old. A visitor who reads for two
      minutes between pages has a session idle that long, and it goes before newer
      pages. Redis knows nothing about which keys matter; under steady memory pressure,
      recency lowers a key's odds but never protects it. `INFO stats` shows
      `evicted_keys` growing.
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
    explanation: Redis evicts tens of keys a second (after a first burst of thousands, when memory first reaches the limit), and the share that are sessions log someone out each time.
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

`web` keeps each visitor's session in Redis as `session:<token>` with a 30-minute
TTL, renewed on every page view. The same Redis holds the page cache, customer
profiles, seat holds, the order streams and the trending board.

## How to investigate

- **Are visitors really losing their sessions?** The *gigtix* dashboard in
  **Grafana** shows visitors logged out per second
  (`gigtix_web_session_misses_total`), with page views and logins.
- **What is Redis doing with its memory?** `redis_memory_used_bytes`,
  `redis_memory_max_bytes`, `redis_evicted_keys_total` and
  `redis_expired_keys_total` are per node, in **Explore**. In the console,
  `INFO memory`, `INFO stats` and `CONFIG GET maxmemory*` show the server's view.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** it started, **what** logs the customers out and **why**
   recently used sessions are not safe.
3. Prove it with a MetricsQL query in **Explore**.
