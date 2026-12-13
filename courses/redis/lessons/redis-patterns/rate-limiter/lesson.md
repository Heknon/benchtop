---
title: A rate limiter that forgets
summary: An INCR followed by an EXPIRE leaves a counter that never resets if the second call doesn't happen. Make the limiter expire whatever happens, then make it count over a sliding window.
kind: code
minutes: 9
stage: failure
concepts: [rate-limiting]
assumes: [Keys that expire]
sources:
- "target/redis/src/t_string.c#incrbyCommand"
- "target/redis/src/expire.c#expireGenericCommand"
- "target/redis/src/t_zset.c#zremrangeGenericCommand"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  events:
  # The program's first command runs at once, but its reply arrives 1.5 s late: longer than
  # the handler's 0.5 s timeout, so that request dies after Redis has executed it.
  - {op: hold, node: redis, cmd: "*", ms: 1500, count: 1, note: "the reply to the first command is held for 1.5 s"}
checks:
- id: lab
  type: commands
  title: The lab delayed the reply to u1's first request
  cmd: "~."
  held: true
  count: {min: 1}
  pass: "The lab held one reply back, as planned."
  fail: "The lab held fewer replies than planned: your program sent fewer commands than the scene needs."
  hint: This check is about the lab, not your program.
- id: expires
  type: keys
  title: "Every limiter key expires, even the one whose request died halfway"
  pattern: "rl:*"
  no_ttl: false
  hint: "Look at u1's first request in the Commands tab: the counter went up, the reply came too late, and the next command of that request was never sent."
- id: u1
  type: report
  title: u1 isn't locked out a window later (5 of 5 allowed)
  json: {u1_after_window: 5}
  hint: "A counter with no TTL never resets: once it passes the limit, the user is refused for good."
- id: limit
  type: report
  title: "u2 got at least 10 of its 21 requests, and never more than 10 in any 2 s"
  json: {u2_allowed: {min: 10}, u2_most_in_window: {max: 10}}
  hint: "A counter per fixed window (on the clock, or started by the first request) resets at a fixed moment: the limit just before it and the limit again just after it are almost 20 requests within 350 ms. In a sorted set, two requests recorded under the same member count as one."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Watch for two separate round trips in one request. Anything that must happen together has to reach Redis together: `pipeline(transaction=True)` sends the commands as one MULTI/EXEC."
- "A sliding window: a sorted set per user, scored by time. Per request, `ZREMRANGEBYSCORE` the entries older than the window, `ZADD` this one, `ZCARD` to count, and set the TTL, all in one transaction."
- "`allow` should return `count <= LIMIT` where `count` comes from the ZCARD in that transaction."
---

Every public API eventually needs a **rate limiter** to keep a single client from starving everyone else. The classic Redis implementation looks deceptively simple—increment a per-user counter and set a TTL on the first request:

```python
count = r.incr(f"rl:{user}")
if count == 1:
    r.expire(f"rl:{user}", WINDOW_S)  # first request starts the clock
return count <= LIMIT
```

It passes every unit test and then breaks silently in production. `INCR` and `EXPIRE` are two separate network round trips. If the web worker times out, crashes, or gets killed during a deploy right after `INCR` executes on Redis, the `EXPIRE` command never arrives. That key now lives forever with a TTL of `-1`. Once the counter passes `LIMIT`, that user is permanently locked out until an engineer manually deletes their key:

```text
u1 request 1                      Redis
INCR rl:u1 ─────────────────────▶ 1 (no TTL set yet!)
  (reply held 1.5 s; 0.5 s timeout fires -> request dies)
EXPIRE rl:u1 2   <-- never sent!
... 2 seconds later ...
INCR rl:u1 ─────────────────────▶ 11 (refused forever!)
```

Sending the update and the expiration together inside a single `MULTI`/`EXEC` transaction (`r.pipeline(transaction=True)`) eliminates that crash window. All queued commands travel in one write and Redis executes either all of them or none of them—even if the client disconnects before reading the reply. Refreshing the TTL on every request is cheap and ensures no key can ever be stranded without one.

### Why fixed windows let bursts slip through

Even with atomic expiry, a fixed-window counter (whether aligned to clock boundaries or started by the first request) has a boundary loophole. With a limit of 10 requests per 2 seconds, a client can send 10 requests at `t=1.75 s` and 10 more at `t=2.05 s`—right after the window resets—pushing 20 requests through in 300 ms:

```text
            limit = 10 per 2 s
t=1.75 s   ██████████  10 allowed  (window 0)
t=2.05 s   ██████████  10 allowed  (window 1) -> 20 in 0.3 s!
```

A **sliding window log** closes that loophole by counting requests over the trailing `WINDOW_S` seconds from *now*. Store each user's request timestamps in a sorted set (`rl:<user>`) with the timestamp as the score, and run four commands inside one `MULTI`/`EXEC` pipeline:

| Step | Command | Purpose |
|---|---|---|
| 1. Prune | `ZREMRANGEBYSCORE rl:u2 0 <now - window>` | Drop entries older than the trailing window |
| 2. Record | `ZADD rl:u2 <now> <unique_member>` | Log this request with a unique member ID |
| 3. Count | `ZCARD rl:u2` | Count how many requests fall in the trailing window |
| 4. Expire | `PEXPIRE rl:u2 <window_ms>` | Clean up idle users automatically |

In `redis-py`, `pipeline(transaction=True)` wraps the four commands in `MULTI`/`EXEC` and returns their replies in order:

```python
p = r.pipeline(transaction=True)
p.zremrangebyscore(key, 0, now - WINDOW_S)
p.zadd(key, {f"{now:.6f}-{uuid.uuid4().hex[:6]}": now})
p.zcard(key)
p.pexpire(key, WINDOW_S * 1000)
count = p.execute()[2]
```

> [!NOTE]
> Adding the request before calling `ZCARD` also counts rejected requests, which keeps an aggressive client throttled until it backs off. If you only want to count *allowed* requests—or want lower memory usage at high throughput—implement the check in a Lua script (sliding-window log or token bucket).

## Common traps

- **Sending `INCR` and `EXPIRE` in two round trips.** If the first request times out before `EXPIRE` is sent, `rl:u1` has no TTL (`-1`) and locks `u1` out permanently.
- **Using a fixed-window counter.** Even with an atomic TTL, a burst straddling the window reset slips up to 2× the limit through in milliseconds.
- **Using the raw timestamp as the sorted-set member.** Two requests arriving in the same microsecond (or with the same formatted timestamp) overwrite each other in `ZADD` instead of counting as two separate requests; always append a unique suffix like `uuid.uuid4().hex[:6]`.

## Try it

In `main.py`, `allow(user)` enforces `LIMIT = 10` requests per `WINDOW_S = 2` seconds using a client with `socket_timeout=0.5`. The starter code does separate `r.incr(key)` and `r.expire(key, WINDOW_S)` calls. The traffic harness runs two tests:

1. **`u1` timeout test:** `u1` sends 10 requests, and the lab delays Redis's reply to the very first command by 1.5 s so the handler's 0.5 s timeout fires mid-request. After waiting a full window (`2.3 s`), `u1` sends 5 more requests.
2. **`u2` boundary burst test:** `u2` sends 1 request just after a 2-second boundary, then 10 requests just before the next boundary and 10 just after it (21 requests total).

Run the starter first and check `rl:u1`'s TTL in the Keys tab. Then rewrite `allow(user)` (leaving the traffic harness untouched) using a sliding-window sorted set inside `r.pipeline(transaction=True)` so that:

1. Every `rl:*` key has a TTL even when a request times out mid-flight.
2. `u1` gets all 5 requests allowed after waiting a window.
3. `u2` gets at least 10 requests allowed overall and never more than 10 within any 2-second span.

### What to look for

In the starter run, the first `INCR` shows `held 1500 ms` in the Commands tab with no `EXPIRE` after it, leaving `rl:u1` with no TTL in the Keys tab and locking `u1` out (`0/5` allowed later). After your fix, `MULTI`, the four sorted-set/expiry commands, and `EXEC` travel together in one round trip, every `rl:*` key in the Keys tab has a TTL of at most 2 seconds, `u1` gets `5/5`, and `u2` never exceeds 10 requests in any 2-second window.
