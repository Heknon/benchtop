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

At 21:02 on a busy evening the login page starts failing and, a minute later, the whole
gigtix web process is down. Redis is up. Its log is quiet. The application log ends with:

```text
redis.exceptions.OutOfMemoryError: command not allowed when used memory > 'maxmemory'.
```

This is the other side of the eviction lesson. With `volatile-lru`, only keys with a TTL
can be evicted, and sessions have none: they last until the user logs out. When memory
is full of them, Redis has nothing it is allowed to evict, so it refuses every command
that may need more memory.

### What Redis does at `maxmemory`

Before running a command, Redis checks memory (`processCommand` in `server.c`). If
`used_memory` is over `maxmemory`, it first tries to evict according to the policy. If
that frees nothing and the command is flagged as one that can grow memory (SET, HSET,
LPUSH, XADD, ...), the client gets an error instead and the command does not run:

```text
SET session:new:181 "{...}"
-OOM command not allowed when used memory > 'maxmemory'.
GET session:42        ->  "user-42"     (reads still work)
DEL session:new:7     ->  (integer) 1   (and so do deletes)
```

redis-py turns the `-OOM` reply into `redis.exceptions.OutOfMemoryError`, a subclass of
`ResponseError`. Unlike a timeout, there is no doubt about the outcome: the write was not
applied. A process that doesn't expect it dies on the first one, and takes every reader
down with it, although reads would have kept working.

`noeviction` (Redis's default) behaves the same way for every key. Under `allkeys-*`
policies a write can only fail if a single value is larger than everything Redis could
evict.

### The task

This run's Redis has `maxmemory 2mb`, `volatile-lru`, and 1,000 sessions already stored.
`main.py` handles 600 requests in turn: page views that check a visitor's session (a GET)
and logins that store a new 6 KB session (a SET without TTL). Memory fills up a little
past halfway (on this lab, after about 180 logins).

Change it so that:

- every request gets an answer (`served` reaches 600): a refused login answers 503,
  "try again in a moment";
- page views keep reading sessions while writes are refused;
- the report counts `logins_ok` and `logins_refused` truthfully;
- nothing else changes: not the server's configuration, not the existing sessions.

## Common traps

- **Catching the wrong exception.** `OutOfMemoryError` is not a connection problem; a
  handler for `ConnectionError` or `TimeoutError` lets it through.
- **Retrying at once.** Memory doesn't free itself in a millisecond; a loop that resends
  the write turns one refusal into hundreds of commands against a server that is already
  in trouble.
- **Reporting the refused login as a success.** The visitor is not logged in; a 200 sends
  them into a page that will ask them to log in again.

## Try it

Run the starter, read the traceback and the Commands tab (look for the first SET with an
error). Then handle the refusal in the login path only.

### What to look for

A run where memory fills partway through: the first logins succeed, the later ones are
refused with `OOM`, and the page views around them keep returning sessions. The two
counts in your report add up to 300 logins and match what the Commands and Keys tabs
show. In production, alert on `errorstat_OOM` in `INFO errorstats` long
before users notice.
