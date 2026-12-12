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

A **rate limiter** answers "may this user make another request now?" The textbook Redis
version is a counter per user that expires:

```python
count = r.incr(f"rl:{user}")
if count == 1:
    r.expire(f"rl:{user}", 60)   # first request starts the clock
return count <= LIMIT
```

It works in every test, and fails in production in a way nobody notices at first. `INCR`
and `EXPIRE` are two round trips. If the process dies, times out or is redeployed between
them, the counter exists with no TTL. It never resets, and once it passes the limit that
user is refused for ever. On this lab, a limiter key whose EXPIRE never ran had TTL −1
(`docs/evidence/client_patterns.out`).

```text
INCR rl:u1      -> 1     (reply late; the handler times out)
EXPIRE rl:u1 2           never sent
...an hour later
INCR rl:u1      -> 4381  refused
```

The fix is to make the counting and the expiry reach Redis as one unit. A transaction
(`MULTI ... EXEC`, which redis-py's `pipeline(transaction=True)` sends in one write) runs
all of its commands or none of them, so a request that dies after sending it leaves a key
with its TTL. Setting the TTL on every request is harmless too, as long as it travels with
the INCR.

### Fixed and sliding windows

A counter that resets at fixed moments (`rl:u2:<minute>`, or an expiry started by the first
request) allows bursts of twice the limit around a reset: the limit just before the
boundary, and again just after it.

```text
         limit 10 per 2 s
 t=1.75 s  ██████████  10 allowed      window 0
 t=2.05 s  ██████████  10 allowed      window 1   20 in 0.3 s
```

A **sliding window** counts requests in the last N seconds, whenever "now" is. In Redis that
is a sorted set per user, with each request's timestamp as its score:

| Step | Command | Why |
|---|---|---|
| forget old requests | `ZREMRANGEBYSCORE rl:u2 0 <now − window>` | entries older than the window no longer count |
| record this one | `ZADD rl:u2 <now> <unique member>` | the member must be unique, or two requests in the same microsecond count as one |
| count | `ZCARD rl:u2` | requests in the last window, this one included |
| expire | `PEXPIRE rl:u2 <window ms>` | an idle user's set disappears |

All four go in one transaction. This version also counts refused requests, so a client that
keeps hammering stays refused until it slows down; a Lua script can record only the allowed
ones. A token bucket in Lua is the other common design.

### The task

`allow(user)` has a limit of 10 requests per 2 s. `main.py` sends:

1. 10 requests from u1, where the lab delays Redis's reply to the first command by 1.5 s; the
   handler's 0.5 s timeout fires and that request is dropped. A window later, 5 more.
2. One request from u2 just after a 2-second boundary, then 10 just before the next boundary
   and 10 just after it.

Change `allow` so that every `rl:*` key expires whatever happens to a request, u1 is allowed
its 5 requests a window later, and u2 gets at least 10 requests and never more than 10 in any 2 s.
Keep the keys under `rl:`.

## Common traps

- **`INCR` then `EXPIRE` in two calls.** The run above leaves `rl:u1` with no TTL.
- **A counter per fixed window.** Always expires, but lets nearly twice the limit through in
  a third of a second, whether the window is on the clock or started by the first request.
- **Non-unique sorted-set members.** `ZADD rl:u2 <now> <now>` overwrites a member when two
  requests share a timestamp, and the user gets more than the limit.

## Try it

Run the starter and open the Keys tab: look at the TTL of `rl:u1`. Then fix the expiry, run
again, and move to a sliding window.

### What to look for

The first INCR shows `held 1500 ms` in the Commands tab, and with the starter no EXPIRE
follows it. With a transaction, MULTI, the commands and EXEC arrive in one round trip, and
the Keys tab shows each `rl:*` key with a TTL of at most 2 s.
