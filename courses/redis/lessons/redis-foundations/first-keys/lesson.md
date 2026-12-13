---
title: Your first keys
summary: Store a value, count with INCR and claim a key with SET NX, from redis-py configured by the environment.
kind: code
minutes: 6
stage: happy
concepts: [keys-strings, decode-responses]
assumes: [Python basics]
sources:
- "target/redis/src/t_string.c#setGenericCommand"
- "target/redis/src/t_string.c#incrbyCommand"
- "target/redis-py/redis/client.py#Redis"
runtime: {timeout: 20}
redis:
  topology: standalone
checks:
- id: greeting
  type: value
  title: "`greeting` holds `hello, redis`"
  key: greeting
  equals: "hello, redis"
  hint: The key is exactly `greeting` and the value exactly `hello, redis`.
- id: visits
  type: value
  title: "`visits` was counted up to 3 with INCR"
  key: visits
  equals: 3
- id: incr
  type: commands
  title: Your program counted with INCR, three times
  cmd: [INCR, INCRBY]
  args: [visits]
  count: 3
  hint: "`r.incr('visits')` sends one INCRBY; reading, adding one and writing back is not the same thing (you will see why in a later lesson)."
- id: nx
  type: commands
  title: It claimed `owner` with SET NX
  cmd: SET
  args: [owner, null, "~(?i)^nx$"]
  count: {min: 1}
  fail: "Your program never sent `SET owner <value> NX`: a plain SET, or EXISTS followed by SET, is not an atomic claim."
  hint: "`r.set('owner', 'you', nx=True)` sends `SET owner you NX`."
- id: nx-kept
  type: value
  title: "The second claim did not overwrite the first: `owner` is `first`"
  key: owner
  equals: first
- id: printed
  type: output
  title: It printed the greeting as text, not bytes
  regex: "^hello, redis$"
  hint: "redis-py returns bytes unless the client is created with `decode_responses=True`; printing bytes shows `b'hello, redis'`."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`redis.Redis.from_url(os.environ['REDIS_URL'], decode_responses=True)` connects to this run's Redis and returns str instead of bytes."
- "`r.set('greeting', 'hello, redis')`, `r.get('greeting')`, `r.incr('visits')`."
- "`r.set('owner', 'first', nx=True)` returns True; a second `r.set('owner', 'second', nx=True)` returns None and changes nothing."
---

Redis is a server that keeps **keys** in memory. Each key holds one value of one
**type**: a string, a hash, a list, a set, a sorted set, a stream, a JSON document.
This lesson uses strings, the simplest type, which also covers numbers: Redis stores
`3` as a string and lets you count with it.

Every operation is a command sent over a TCP connection: `SET greeting "hello, redis"`,
`GET greeting`, `INCR visits`. Each command is **atomic**: Redis runs one command at a
time, so two clients that both run `INCR visits` always end up with 2, never 1.

### Where redis-py gets its settings

A well-written program does not hard-code a host or a password. The lab starts a Redis
server for every run and passes its address in the environment:

| Variable | What it is |
|---|---|
| `REDIS_URL` | `redis://:<password>@<host>:<port>/0`, this run's server |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | the same, in parts |

```python
import os
import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
r.set("city", "Lisbon")
print(r.get("city"))         # Lisbon
print(r.incr("hits"))         # 1 (the key didn't exist: INCR starts from 0)
print(r.set("job", "a", nx=True), r.set("job", "b", nx=True))   # True None
```

`decode_responses=True` makes redis-py turn the bytes Redis sends into `str`. Without
it every reply is `bytes`, which is right for binary data and a surprise everywhere
else.

`SET ... NX` sets the key only if it does not exist. It is how one process claims
something (a job, a seat, a lock) in a single atomic step.

### The task

Write a program that:

1. connects with `REDIS_URL` and `decode_responses=True`,
2. sets `greeting` to `hello, redis`, reads it back and prints it,
3. counts `visits` up to 3 with three INCR calls,
4. claims `owner` with SET NX, first with the value `first`, then tries again with
   `second` (the second claim must not change anything).

### What to notice in the results

Open the **Commands** tab after the run. Besides your commands you will see what
redis-py sends when it connects (`HELLO`, `CLIENT SETINFO`), marked as handshake. The
**Keys** tab shows what Redis holds when your program has finished.
