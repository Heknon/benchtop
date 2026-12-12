---
title: The page that times out every few minutes
summary: Event pages hang for a few seconds every couple of minutes, then they're fine. The database team says eventdb is being hammered.
kind: incident
minutes: 12
stage: capstone
concepts: [cache-stampede, ttl-expiry]
assumes: [The stampede at expiry]
tools: [victoriametrics:dashboards, victoriametrics:explore]
console:
  examples:
  - SCAN 0 MATCH page:e1* COUNT 1000
  - TTL page:e1
  - TTL page:e17:venue
  - INFO stats
  - INFO keyspace
incident:
  duration_s: 900
  timeline:
  - at: 0
    load: 30
  - at: {min: 150, max: 420}
    fault: true
    set:
      web: {ttl_sync: true, ttl_s: 120}
hints:
- Line up the slow pages with eventdb's queries and web's cache misses. Do they come at random, or on a beat?
- Read the TTL of several cached page parts, for different events, a few seconds apart.
- When a cached part expires, how many requests rebuild it from eventdb at the same moment, and how many parts expire together?
quiz:
  questions:
  - id: start
    kind: time
    prompt: When did the pages start to hang? (to the minute)
    tolerance_s: 60
    hint: Look for the first burst of eventdb queries or cache misses on the dashboard.
  - id: cause
    prompt: What makes eventdb busy every couple of minutes?
    options:
    - {id: sync, label: "Every cached page part now expires at the same moment, and each request that misses queries eventdb"}
    - {id: eviction, label: "Redis evicts the page cache when memory fills, and the pages are rebuilt all at once"}
    - {id: db, label: "eventdb runs a maintenance job every two minutes and its queries slow down meanwhile"}
    - {id: trending, label: "The trending job reads every event every few minutes and fills eventdb's queue"}
    answer: sync
    explanation: >-
      web now caches each page part "until the next refresh": the TTL runs to the next
      2-minute boundary, so all 200 parts (40 events, 5 parts each) expire together.
      `TTL` on any two parts reads the same number. At the boundary every page view
      misses, and each miss queries eventdb; eventdb takes four queries at a time and
      slows as its queue grows, so pages hang for a few seconds until the parts are
      back in the cache.
  - id: mechanism
    prompt: Why does a burst of misses become a pile of identical eventdb queries?
    options:
    - {id: nolock, label: "Nothing makes later requests wait for the first rebuild, so each one queries eventdb for the same page"}
    - {id: lazy, label: "Redis deletes expired keys lazily, so web reads stale data and queries eventdb to correct it"}
    - {id: pool, label: "web's Redis pool runs out of connections at the boundary and falls back to eventdb"}
    - {id: retry, label: "Redis times out under the load and web's client retries each miss against eventdb"}
    answer: nolock
    explanation: >-
      Cache-aside rebuilds on a miss. With many requests for the same key in the same
      second and no coordination, every one of them rebuilds it: a stampede. The
      remedies work together: jitter the TTL so keys expire apart; let one request
      rebuild (a short `SET rebuild:<key> NX PX` lock) while the others wait briefly
      or serve the stale value; or refresh hot keys early, before they expire. Before
      this change, gigtix did both: TTL plus random jitter, and one rebuild at a time.
  - id: evidence
    kind: query
    backend: victoriametrics
    language: metricsql
    prompt: Write a query that shows eventdb's busiest moment over the last 10 minutes, in queries per second over 30-second windows.
    must_include: [gigtix_eventdb_queries_total]
    must_match:
    - {pattern: "rate\\(|increase\\(", message: "`gigtix_eventdb_queries_total` counts every query since gigtix started; take a `rate` over 30 seconds to get queries per second."}
    - {pattern: "_over_time\\(", message: "One instant shows what eventdb does right now, which may be a quiet moment. Take the maximum of the rate over the last 10 minutes (a subquery such as `[10m:15s]`)."}
    mistakes:
    - {pattern: "(rate|increase)\\([^)]*\\[\\d+m\\]", message: "A window of a minute or more spreads each burst over the quiet time around it. Use 30-second windows, as asked."}
    expect:
      value: {gt: 12, lt: 300}
    hint: "Take the 30-second rate of eventdb queries, then its maximum over 10 minutes; a subquery (`[10m:15s]`) evaluates the rate at many moments."
    placeholder: max_over_time(sum(rate(...[30s]))[10m:15s])
    explanation: Before the change eventdb answered one or two queries a second. Now it is idle between boundaries and gets 15 to 20 a second for about half a minute at each 2-minute boundary. An average over minutes hides that.
sources:
- "docs/evidence/client_patterns.py"
- "scenarios/gigtix/app.py#page_ttl"
- "scenarios/gigtix/app.py#rebuild"
- "metric:gigtix_eventdb_queries_total"
- "metric:gigtix_web_cache_misses_total"
---

**#web, 11:30**: *"Event pages hang for a few seconds every couple of minutes,
then they're fine again. The database team says eventdb is being hammered and
wants to add replicas. A caching change and a new venue feed both went out this
week."*

An event page is built from five parts (the event, its seat map, line-up, venue
and reviews). `web` keeps each part in Redis under `page:<event>[:part]`, and
on a miss reads it from eventdb, a database that answers in 40 to 80 ms, four
queries at a time.

## How to investigate

- **When are pages slow, and what else happens then?** The *gigtix* dashboard in
  **Grafana** has page time, cache hits and misses and eventdb's queries.
  **Explore** lets you query `gigtix_page_duration_seconds`,
  `gigtix_web_cache_misses_total` and `gigtix_eventdb_queries_total` yourself.
- **What is in the cache?** In the console, `SCAN 0 MATCH page:e1* COUNT 1000`
  lists one event's parts; `TTL` shows how long a key has left.

## Your job

1. Press **Start incident**. gigtix runs normally for a few minutes, then
   something changes. The incident runs for 15 minutes.
2. Find **when** the pages started to hang, **what** makes eventdb busy and
   **why** a burst of misses becomes so many queries.
3. Prove it with a MetricsQL query in **Explore**.
