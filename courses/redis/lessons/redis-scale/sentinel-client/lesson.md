---
title: Connecting through Sentinel
summary: Ask Sentinel where the primary and the replicas are, send writes to the primary and reads to a replica, without a single hard-coded address.
kind: code
minutes: 8
stage: happy
concepts: [sentinel-clients]
assumes: [Stale reads from a replica]
sources:
- "target/redis-py/redis/sentinel.py#Sentinel"
- "target/redis-py/redis/sentinel.py#SentinelConnectionPool"
- "docs/evidence/replication.py"
runtime: {timeout: 30}
redis:
  topology: sentinel
  sentinel: {down_after_ms: 1500, failover_timeout_ms: 6000}
checks:
- id: asked
  type: commands
  title: Your program asked a Sentinel for the addresses
  cmd: SENTINEL
  node: "~^sentinel-"
  count: {min: 1}
  hint: "A Sentinel answers `SENTINEL get-master-addr-by-name lab` and `SENTINEL replicas lab`. `redis.sentinel.Sentinel` sends them for you."
- id: writes
  type: commands
  title: "All 300 writes went to the primary"
  cmd: SET
  node: primary
  err: none
  count: 300
- id: reads
  type: commands
  title: "All 300 reads went to a replica"
  cmd: GET
  node: "~^replica-"
  err: none
  count: 300
  hint: "`master_for(...)` gives a client for the primary; `slave_for(...)` gives one that connects to a replica."
- id: report
  type: report
  title: "Your report says how many replicas Sentinel knows about"
  json: {replicas: 2}
  hint: "`sentinel.discover_slaves('lab')` returns the replicas' addresses."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`from redis.sentinel import Sentinel`; `SENTINELS` is `host:port,host:port,host:port`."
- "Pass the password twice: `sentinel_kwargs={'password': pw}` is for the Sentinels themselves, `password=pw` on `master_for`/`slave_for` is for the Redis servers."
- "Print one JSON line, for example `{\"primary\": \"10.0.0.5:21002\", \"replicas\": 2}`."
---

Your service's config says `REDIS_URL=redis://10.0.0.5:6379`. At 3 a.m. that host dies, a
replica is promoted, and every app instance keeps dialing a dead IP—or, once the old host
reboots as a replica, slams into `READONLY You can't write against a read only replica`.
Someone wakes up, edits config, and restarts the fleet.

## How Sentinel discovery works

**Redis Sentinel** removes the hardcoded Redis address. An odd number of Sentinel processes
(three in this lab) continuously monitor a primary and its replicas under a logical
**service name** (configured with `sentinel monitor lab ...`). When the primary fails, the
Sentinels reach quorum, elect a leader, promote a replica, and reconfigure the remaining
replicas.

Just as importantly, Sentinels act as the live address book for your clients:

```text
  client
    |  1. SENTINEL get-master-addr-by-name lab
    |     SENTINEL replicas lab
    v
+------------------------+
| sentinel-1..3 (quorum) |   watch health & run failover
+------------------------+
    |
    +---> primary   (writes)
    +---> replica-1 (reads)
    +---> replica-2 (reads)
```

Instead of pointing your application at one Redis host, you give it the list of Sentinel
addresses and the service name (`lab`). Whenever a connection pool needs a fresh socket—at
startup or after a broken connection—it asks a Sentinel who the current primary or replicas
are, connects to that address, and verifies the node's role.

## Connecting with redis-py

In `redis-py`, `Sentinel` wraps that discovery inside a `SentinelConnectionPool`:

```python
from redis.sentinel import Sentinel

sentinel = Sentinel(
    [("10.0.0.5", 26379), ("10.0.0.6", 26379), ("10.0.0.7", 26379)],
    sentinel_kwargs={"password": pw},  # auth for the Sentinels
    socket_timeout=0.5,
)

primary = sentinel.master_for("lab", password=pw, socket_timeout=0.5, decode_responses=True)
replica = sentinel.slave_for("lab", password=pw, socket_timeout=0.5, decode_responses=True)
```

`master_for` and `slave_for` return ordinary `Redis` clients whose pool queries Sentinel
automatically when opening connections. `slave_for` rotates across healthy replicas and
falls back to the primary only if no replica is available. You can also inspect the current
topology directly with `sentinel.discover_master(name)` (returns `(host, port)`) and
`sentinel.discover_slaves(name)` (returns a list of `(host, port)` tuples).

> [!IMPORTANT]
> Pass the password in **both** places: `sentinel_kwargs={"password": pw}` authenticates
> to the Sentinel processes, while `password=pw` on `master_for`/`slave_for` authenticates
> to the Redis primary and replicas.

| Environment variable | What it is |
|---|---|
| `SENTINELS` | comma-separated Sentinel addresses (`host:port,host:port,...`) |
| `SENTINEL_MASTER` | the service name the Sentinels monitor (`lab`) |
| `REDIS_PASSWORD` | password for both the Sentinels and the Redis servers |
| `REDIS_URL` | the starting primary address (used by the starter only) |

## Common traps

- **Passing the password only once.** Omitting `sentinel_kwargs={"password": pw}` fails
  during discovery; omitting `password=pw` on `master_for`/`slave_for` fails when sending
  `SET` or `GET`.
- **Discovering once and building a plain `redis.Redis` client.** Calling
  `discover_master` at startup and hardcoding that host into `redis.Redis` breaks again on
  the very next failover, because nothing re-queries Sentinel when the socket drops.
- **Passing `"host:port"` strings instead of `(host, port)` tuples.** `Sentinel(...)`
  expects a list of `(str, int)` pairs.

## Try it

`main.py` currently writes 300 `event:*` keys and reads 300 of them back through a single
hardcoded `REDIS_URL` connection.

1. Parse `SENTINELS` into `(host, int(port))` tuples and create a `Sentinel` instance using
   `REDIS_PASSWORD`.
2. Replace `primary` and `replica` with `sentinel.master_for(...)` and
   `sentinel.slave_for(...)` for `SENTINEL_MASTER`.
3. Update the final JSON line so `"primary"` is `"<host>:<port>"` from
   `sentinel.discover_master(...)` and `"replicas"` is the number of replicas from
   `sentinel.discover_slaves(...)`.

### What to look for

In the **Commands** tab, the first entries hit `sentinel-*` nodes (`SENTINEL
get-master-addr-by-name`, `SENTINEL replicas`). After discovery, all 300 `SET` commands go
to `primary` and all 300 `GET` commands go to `replica-*`. Open the **Topology** tab to see
the three Sentinels alongside the primary and its two replicas. In **Surviving a failover**,
you will kill the primary underneath this client.
