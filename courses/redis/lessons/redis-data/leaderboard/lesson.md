---
title: A trending leaderboard
summary: Keep a live "trending events" ranking in a sorted set, scored on each page view, and read the top 10 and one event's rank.
kind: code
minutes: 8
stage: happy
concepts: [sorted-sets]
assumes: [Objects as hashes]
sources:
- "target/redis/src/t_zset.c#zaddCommand"
- "target/redis/src/t_zset.c#zincrbyCommand"
runtime: {timeout: 30}
redis:
  topology: standalone
checks:
- id: zset
  type: keys
  title: "`trending` is a sorted set"
  pattern: trending
  count: 1
  key_type: zset
- id: all-events
  type: value
  title: Every viewed event is in the ranking
  key: trending
  length: 40
- id: order
  type: value
  title: The ranking's top 10 is in the right order
  key: trending
  order: desc
  ordered: true
  members: ["event:27", "event:5", "event:40", "event:35", "event:28", "event:16", "event:10", "event:30", "event:32", "event:7"]
  hint: Each view must add exactly one to its event's score.
- id: zincrby
  type: commands
  title: Scores were incremented in Redis as views arrived
  cmd: ZINCRBY
  args: [trending]
  count: {min: 1}
  hint: Counting in a Python dict and writing totals at the end works for one process; a site runs many, and the ranking would only update when they finish.
- id: top
  type: report
  title: Your report lists the same top 10, most viewed first
  json: {top: ["event:27", "event:5", "event:40", "event:35", "event:28", "event:16", "event:10", "event:30", "event:32", "event:7"]}
  hint: "Report member names only, as a list. A sorted set reads lowest score first unless you ask for the reverse."
- id: rank
  type: report
  title: Your report gives event:36's position
  json: {rank: 10}
  hint: "Position 0 is the most viewed event. ZRANK counts from the lowest score."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.zincrby('trending', 1, event)` adds 1 to the member's score and creates it at 0 first if needed."
- "`r.zrange('trending', 0, 9, desc=True)` reads the 10 highest scores; `withscores=True` adds the scores."
- "`r.zrevrank('trending', member)` counts from the highest score; `r.zrank` from the lowest."
---

"Trending now" on a ticketing site is a ranking that changes with every page view. In a
relational database it is a `views` table and a `GROUP BY ... ORDER BY count DESC LIMIT
10` on every home page load, which gets slower as the table grows. Counting in your
application's memory is fast but each process sees only its own views.

A **sorted set** keeps members ordered by a numeric score, and keeps them ordered as
scores change. Each member is unique; its score is a float.

```text
trending   member     score
           event:14   97      <- ZINCRBY trending 1 event:14 makes it 98
           event:3    64
           event:22   12
           ...
```

| Command | redis-py | Cost |
|---|---|---|
| `ZINCRBY key n m` | `r.zincrby(key, n, m)` | O(log N): add to a score, create the member if needed |
| `ZADD key score m` | `r.zadd(key, {m: score})` | O(log N): set a score (flags `NX`, `XX`, `GT`, `LT`, `INCR`) |
| `ZRANGE key 0 9 REV` | `r.zrange(key, 0, 9, desc=True)` | O(log N + 10): the 10 highest |
| `ZREVRANK key m` | `r.zrevrank(key, m)` | O(log N): position from the top, 0-based |
| `ZSCORE key m` | `r.zscore(key, m)` | O(1) |
| `ZRANGE key min max BYSCORE` | `r.zrange(key, a, b, byscore=True)` | members in a score range |

Ranges are by position (`0 9`) or by score (`BYSCORE`); `REV` (redis-py: `desc=True`)
reverses the order, so position 0 is the highest score. Ties are ordered by member name.

The same structure serves other orderings: a time-ordered index (score = Unix time,
`BYSCORE` for "the last hour"), a priority queue (`ZPOPMIN`), a sliding-window rate
limiter. For "trending in the last hour" rather than "ever", one sorted set per hour,
combined with `ZUNIONSTORE`, or scores that decay, keep old views from dominating.

## Common traps

- **Reading from the wrong end.** `ZRANGE trending 0 9` without `REV` returns the
  *least* viewed events.
- **ZRANK for "position in the ranking".** It counts from the lowest score; a ranking
  wants ZREVRANK.
- **Totals computed in Python.** The ranking is right only at the end, and only for one
  process.

## Try it

`views.page_views()` returns the last hour's 2,000 page views, in order. Change the
starter so that each view adds one to its event's score in `trending`, then report the
10 most viewed events (names only, most viewed first) and the position of `event:36`
(0 = most viewed).

### What to look for

The program prints the top 10 with their scores, a few hundred views at the top. In the
Commands tab, one ZINCRBY per view.
