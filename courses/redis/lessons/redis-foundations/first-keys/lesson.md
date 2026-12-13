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

When your application runs across multiple web workers or containers, a plain Python
dictionary in memory can't be shared between them. One worker increments a counter or
claims a background job, and the other workers have no idea. A relational database can
coordinate shared state, but hitting disk for ephemeral counters, locks, or session
tokens is slow and heavy.

Redis solves this by keeping **keys** in memory inside a fast, shared server. Every key
holds one value of a specific **type** — string, hash, list, set, sorted set, or stream.
Strings are the simplest type, and they also handle numbers: Redis stores `3` as a
string of bytes and can parse and increment it atomically.

### How Redis executes commands

Every operation is a command sent over a TCP connection (`SET`, `GET`, `INCR`). Under
the hood, Redis runs a **single-threaded command loop**:

```text
  worker 1 --[ INCR visits ]--\
                               +--> [ Redis loop ] -> memory
  worker 2 --[ INCR visits ]--/     (1 cmd at a time)
```

Redis finishes one command completely before starting the next. Because commands never
overlap, each individual command is **atomic**: if two workers both send `INCR visits`
at the exact same millisecond, Redis runs one, then the other, and `visits` is
guaranteed to reach `2` — never `1`.

### Connecting with redis-py and decoding replies

Production code never hard-codes hosts or passwords. This lab starts a fresh Redis
server for every run and passes its connection details through environment variables:

| Variable | What it holds |
|---|---|
| `REDIS_URL` | `redis://:<password>@<host>:<port>/0` for this run's server |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD` | The same settings split into parts |

On the wire, Redis strings are binary-safe byte sequences — Redis does not care whether
you store UTF-8 text or a PNG image. Because of that, `redis-py` returns Python `bytes`
(like `b'Lisbon'`) by default. For text data, pass `decode_responses=True` so `redis-py`
decodes replies into regular Python `str`:

```python
import os
import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

r.set("city", "Lisbon")
print(r.get("city"))          # 'Lisbon' (without decode_responses: b'Lisbon')
print(r.get("missing-key"))   # None
```

### Atomic counters and claims

Two string commands do heavy lifting in real systems because each completes in a single
atomic step:

```python
# INCR creates a missing key at 0, adds 1, and returns the new int
print(r.incr("hits"))                       # 1
print(r.incr("hits"))                       # 2

# SET ... NX ("only if Not eXists") claims a key atomically
print(r.set("job:42", "worker-a", nx=True)) # True  (key was created)
print(r.set("job:42", "worker-b", nx=True)) # None  (already taken; unchanged)
```

Notice the return values: `r.incr(...)` returns an `int`, and `r.set(..., nx=True)`
returns `True` when it wins the claim and `None` (not `False`) when the key already
exists.

## Common traps

- **Forgetting `decode_responses=True`.** Printing a `bytes` reply outputs
  `b'hello, redis'` instead of `hello, redis`, and comparing `r.get("city") == "Lisbon"`
  silently evaluates to `False`.
- **Checking `EXISTS` before `SET`.** Writing `if not r.exists("owner"): r.set(...)`
  leaves a race window between the two commands where another worker can claim the key.
  Always use `nx=True` so the check and write happen in one command.
- **Read-modify-write in Python.** Reading a counter with `GET`, adding `1` in Python,
  and writing it back with `SET` loses updates under concurrency. Use `INCR` instead.

## Try it

`main.py` currently connects using `REDIS_URL` without `decode_responses=True` and has
three `TODO`s. Update `main.py` so that it:

1. Connects with `REDIS_URL` and `decode_responses=True`.
2. Sets `greeting` to `hello, redis`, reads it back, and prints it.
3. Increments `visits` up to `3` using three `INCR` calls.
4. Claims `owner` with `SET ... NX`: first with `"first"`, then attempts a second claim
   with `"second"` so the existing value `"first"` is preserved.

### What to look for

Your output should print `hello, redis` (no `b'...'` prefix). Open the **Commands** tab
after the run: you will see `redis-py`'s connection handshake (`HELLO`, `CLIENT SETINFO`)
followed by your `SET`, `GET`, and `INCR` commands. The **Keys** tab should show
`greeting` (`hello, redis`), `visits` (`3`), and `owner` (`first`).

