---
title: When memory is full
summary: Redis refuses writes when it is full and has nothing it may evict. Keep the app serving reads and turn the refused writes into a clear answer.
kind: code
minutes: 8
stage: failure
concepts: [oom-errors, maxmemory-eviction]
assumes: [Choosing an eviction policy]
sources:
- "target/redis/src/server.c#processCommand"
- "target/redis/redis.conf:1160"
- "docs/evidence/memory.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  config: {maxmemory: 2mb, maxmemory-policy: volatile-lru}
  seed:
  - {gen: strings, pattern: "session:{i}", value: "user-{i}", count: 1000}
checks:
- id: refused
  type: commands
  title: Redis refused writes during the run (memory filled up)
  cmd: SET
  err: OOM
  count: {min: 1}
  pass: Redis refused writes with OOM once memory was full.
  hint: "This check is about the lab: the server has `maxmemory 2mb` and `volatile-lru`. If nothing was refused, did the program change the server's configuration?"
- id: served
  type: report
  title: All 600 requests got an answer
  json: {served: 600}
  hint: "One refused write should cost one login, not the process. Which exception does redis-py raise for `OOM command not allowed`?"
- id: reads
  type: commands
  title: Page views kept reading sessions while writes were refused
  cmd: GET
  args: ["~^session:"]
  err: none
  count: {min: 300}
- id: refused-counted
  type: report
  title: "`logins_refused` matches the writes Redis refused, one each"
  compare:
    logins_refused: {commands: {cmd: SET, err: OOM}}
  hint: "Count each refused login once, and don't send the same write again straight away: memory won't have changed in a millisecond."
- id: ok-counted
  type: report
  title: "`logins_ok` matches the new sessions stored"
  compare:
    logins_ok: {keys: "session:new:*"}
  hint: "A login whose session was refused is not a successful login, even if the program carried on."
- id: kept
  type: keys
  title: The 1,000 existing sessions are untouched
  pattern: "session:[0-9]*"
  count: 1000
  hint: "Making room by deleting other people's sessions logs them out."
- id: policy
  type: config
  title: The server's eviction policy is still volatile-lru
  key: maxmemory-policy
  equals: volatile-lru
  hint: "The policy is ops' decision and protects the sessions (see the eviction lesson). The app's job is to cope when writes are refused."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read the last line of the output: the exception's class name is the one to catch."
- "`OutOfMemoryError` is a `ResponseError`: Redis answered. It is not a `ConnectionError`, so a handler for connection problems won't see it."
- "Catch it around the write only, count the login as refused and return 503; reads don't need a handler."
---

At 21:02 on a busy evening, gigtix's login endpoint starts throwing exceptions and a
minute later the entire web process crashes. Redis is still up and its log is quiet. The
application traceback ends with:

```text
redis.exceptions.OutOfMemoryError: command not allowed when used memory > 'maxmemory'.
```

This is the flip side of protecting sessions with `volatile-lru`. Because sessions have no
TTL, Redis refuses to evict them. When non-expiring keys eventually fill `maxmemory`, Redis
has no eligible keys left to drop, so it rejects every command that could allocate more
memory.

## What Redis does at `maxmemory`

Before executing any command, Redis checks `used_memory` against `maxmemory` inside
`processCommand`:

```text
client command
   │
   ▼
used_memory > maxmemory?
   ├─ no  ──► run command normally
   └─ yes ──► try eviction per policy
                 │
                 ├─ freed enough ──► run command
                 └─ still full:
                      ├─ read / DEL ──► runs normally
                      └─ write (SET) ─► -OOM (never applied)
```

Commands flagged as memory-growing (`SET`, `HSET`, `LPUSH`, `SADD`, `XADD`) are rejected
before they touch the dataset:

```text
SET session:new:181 "{...}"
-OOM command not allowed when used memory > 'maxmemory'.
GET session:42        ->  "user-42"     (reads still work)
DEL session:new:7     ->  (integer) 1   (deletes still work)
```

In `redis-py`, that `-OOM` reply becomes `redis.exceptions.OutOfMemoryError`, a subclass of
`ResponseError` — **not** `ConnectionError` or `TimeoutError`. Redis answered cleanly and
the TCP connection is healthy. Better yet, unlike a network timeout, there is zero
ambiguity: the write was **not** applied, so there is nothing to roll back.

If the web process lets `OutOfMemoryError` go uncaught, one refused login crashes the
worker and takes down every read request with it — even though `GET` and `DEL` keep
working normally.

```python
try:
    r.set(key, payload)
except redis.exceptions.OutOfMemoryError:
    # Write was refused; surface 503 and keep serving reads
    ...
```

> [!NOTE]
> `noeviction` (Redis's default) hits this exact path as soon as memory is full. Under
> `allkeys-*`, `-OOM` is rare and only happens if a single write is larger than everything
> Redis can evict.

## Common traps

- **Catching `ConnectionError` or `TimeoutError`.** `OutOfMemoryError` inherits from
  `ResponseError`, because the server explicitly replied. A network-error handler misses
  it completely.
- **Retrying immediately in a tight loop.** Memory does not free itself in a millisecond.
  Hammering a full Redis with retries turns one refusal into hundreds of wasted commands.
- **Returning 200 or counting a refused login as `logins_ok`.** The session was never
  stored; telling the user they are logged in sends them straight into a broken 401 loop.
- **Changing `maxmemory-policy` or deleting existing sessions from app code.** Eviction
  policy is an operational boundary that protects logged-in users; the app's job is to
  degrade gracefully on writes while keeping reads alive.

## Try it

This lab's Redis runs with `maxmemory 2mb`, `volatile-lru`, and 1,000 existing `session:*`
keys. `main.py` handles 600 alternating requests: page views (`check_session`, which calls
`GET`) and logins (`login`, which calls `SET` with a 6 KB payload and no TTL). Memory
fills up partway through the run.

1. Run the starter and inspect the traceback and the Commands tab to see the first `SET`
   that returns `OOM`.
2. Handle `OutOfMemoryError` inside `login()` only: increment `stats["logins_refused"]`
   and return `503` without retrying or modifying existing sessions or server config.
3. Let `check_session()` keep serving reads so all 600 requests complete and the final
   JSON summary reports truthful `served`, `logins_ok`, and `logins_refused` counts.

### What to look for

The run finishes cleanly with `served: 600`. Early logins succeed (`logins_ok`), later
logins fail with `OOM` (`logins_refused`), the two counts sum to 300 and match the Keys
and Commands tabs, and all 1,000 original `session:*` keys stay intact. In production,
alert on `errorstat_OOM` in `INFO errorstats` before users hit this wall.

