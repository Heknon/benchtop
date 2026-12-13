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

Every ticketing home page wants a live "Trending now" list—and often a badge on each event page like "Currently #11 most viewed". In a relational database, that means logging every page view and running `GROUP BY event_id ORDER BY COUNT(*) DESC LIMIT 10` on each request, which turns into a table scan as traffic grows. Counting in a Python dict inside your web server is fast, but each app instance only sees its own traffic, and the totals vanish on restart.

A Redis **sorted set** (`zset`) maintains a live ranking as writes arrive. Every member is a unique string paired with a 64-bit floating-point score, and Redis keeps the set ordered by score at all times.

### How sorted sets work under the hood

To make both score lookups and rank queries fast, a sorted set maintains two internal indexes over the same members:

- A **hash table** mapping `member -> score`, so checking a member's score (`ZSCORE`) is O(1).
- A **skiplist** ordered by `(score, member)` ascending, so updating a score, slicing the top K, or finding a member's rank is O(log N) regardless of how many items are in the set.

```text
trending (sorted set)
  Hash table (O(1))     Skiplist (O(log N), low -> high)
  event:27 -> 312       [e:9, 4] .. [e:5, 289] [e:27, 312]
  event:5  -> 289       ^ ZRANK 0              ^ ZREVRANK 0
```

When two members have the exact same score, Redis breaks ties lexicographically by member name (`"event:10"` comes before `"event:2"`).

| Command | redis-py | Complexity and purpose |
|---|---|---|
| `ZINCRBY key n m` | `r.zincrby(key, n, m)` | O(log N): add `n` to `m`'s score (creates `m` at `0` first if missing) |
| `ZADD key score m` | `r.zadd(key, {m: score})` | O(log N): set a score directly (supports `NX`, `XX`, `GT`, `LT`) |
| `ZRANGE key 0 9 REV` | `r.zrange(key, 0, 9, desc=True)` | O(log N + 10): top 10 members, highest score first |
| `ZREVRANK key m` | `r.zrevrank(key, m)` | O(log N): 0-based position from the highest score (`None` if missing) |
| `ZSCORE key m` | `r.zscore(key, m)` | O(1): current float score for `m` |
| `ZRANGE key a b BYSCORE` | `r.zrange(key, a, b, byscore=True)` | O(log N + M): members with scores in `[a, b]` |

Notice the ordering direction: `ZRANGE` and `ZRANK` count from the **lowest** score by default. For a leaderboard where higher is better, pass `desc=True` to `zrange` and use `zrevrank` for rank:

```python
r.zincrby("trending", 1, "event:27")                    # returns new score as float
r.zrange("trending", 0, 9, desc=True)                   # ["event:27", "event:5", ...]
r.zrange("trending", 0, 9, desc=True, withscores=True)  # [("event:27", 312.0), ...]
r.zrevrank("trending", "event:36")                      # 0 = highest score
```

### Beyond leaderboards

Because the score is any float, sorted sets power several patterns beyond rankings:

- **Time-ordered indexes:** use a Unix timestamp as the score and query a window with `byscore=True`.
- **Delayed job queues / reminders:** score each item by its due timestamp and pop ready items with `ZRANGE ... BYSCORE` or `ZPOPMIN`.
- **Time-windowed trending:** to show "trending in the last hour" instead of "all time", write views into per-hour buckets (`trending:2026-12-19:14`) and combine recent buckets with `ZUNIONSTORE`, or apply periodic decay.

## Common traps

- **Forgetting `desc=True` on `zrange`.** `r.zrange("trending", 0, 9)` returns the 10 *least* viewed events because sorted sets are stored ascending by score.
- **Using `zrank` instead of `zrevrank`.** `zrank` counts from the lowest score up, so the #1 trending event would get rank `N - 1` instead of `0`.
- **Aggregating counts in Python first.** Tallying into a local `Counter` and calling `ZADD` once at the end hides live updates while traffic is arriving and breaks as soon as you run more than one application process.

## Try it

`main.py` loops over 2,000 page views from `views.page_views()` and currently does nothing inside the loop, leaving `top = []` and `rank = None`. Update `main.py` so that:

1. Each page view increments its event's score by 1 in the `trending` sorted set using `r.zincrby`.
2. `top` holds the 10 most viewed event names (strings only, highest score first).
3. `rank` holds the 0-based position of `"event:36"` from the top (0 = most viewed).

### What to look for

Your final JSON report lists the top 10 event names in descending order of views and reports `event:36`'s rank. In the Commands tab, you should see one `ZINCRBY` per view, and in the Keys tab `trending` appears as a `zset` with 40 members.

