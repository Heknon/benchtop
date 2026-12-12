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

Your service's configuration says `REDIS_URL=redis://10.0.0.5:6379`. At 3 a.m. that
machine dies, a replica is promoted, and every instance of the service keeps connecting to
an address that no longer answers, or, once the old machine is back as a replica, answers
`READONLY You can't write against a read only replica`. Someone edits the configuration
and restarts everything.

**Sentinel** removes the fixed address. A few Sentinel processes (three here) watch the
primary and its replicas, agree when the primary is down, and promote a replica. They also
answer the question "who is the primary of `lab` right now?":

```text
SENTINEL get-master-addr-by-name lab   -> 10.0.0.5 21002
SENTINEL replicas lab                  -> 10.0.0.5:21003, 10.0.0.5:21004 (and their state)
```

A client configured with the Sentinels' addresses asks them, connects to the answer, and
asks again whenever a connection fails. In redis-py:

```python
from redis.sentinel import Sentinel

sentinel = Sentinel([("10.0.0.5", 26379), ("10.0.0.6", 26379), ("10.0.0.7", 26379)],
                    sentinel_kwargs={"password": pw}, socket_timeout=0.5)
primary = sentinel.master_for("lab", password=pw, socket_timeout=0.5)
replica = sentinel.slave_for("lab", password=pw, socket_timeout=0.5)
```

`master_for` and `slave_for` return ordinary `Redis` clients whose connection pool asks the
Sentinels for an address each time it opens a connection. `slave_for` picks a replica (and
rotates between them); it falls back to the primary only when no replica is available.
`"lab"` is the **service name** the Sentinels were configured to monitor (`sentinel monitor
lab ...`), so one set of Sentinels can watch several primaries.

| Environment variable | What it is |
|---|---|
| `SENTINELS` | the three Sentinels, `host:port,...` |
| `SENTINEL_MASTER` | the service name they monitor (`lab`) |
| `REDIS_PASSWORD` | the password for the servers and the Sentinels |
| `REDIS_URL` | the primary at the start of the run (for comparison only) |

### The task

`main.py` writes 300 events and reads 300 of them back, all through one fixed address.
Make it discover the primary and the replicas through Sentinel, send the writes to the
primary and the reads to a replica, and print one JSON line with the primary's address and
the number of replicas (`replicas`).

## Try it

Replace the two clients with `master_for` and `slave_for`, and run it.

### What to look for

In **Commands**, the first records are on `sentinel-*` nodes: the discovery. Then the
`SET`s on `primary` and the `GET`s on one of the replicas. The **Topology** tab shows the
three Sentinels next to the primary and its two replicas. **Surviving a failover** kills the
primary under this client.
