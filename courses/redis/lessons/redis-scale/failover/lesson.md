---
title: Surviving a failover
summary: Kill the primary under a writer and keep going. Connect through Sentinel, retry only for the failover window, and count what was acknowledged.
kind: code
minutes: 10
stage: failure
concepts: [sentinel-failover, sentinel-clients]
assumes: [Connecting through Sentinel]
sources:
- "target/redis/src/sentinel.c#sentinelFailoverSelectSlave"
- "target/redis/sentinel.conf:133"
- "target/redis-py/redis/sentinel.py#SentinelConnectionPool"
- "docs/evidence/replication.py"
runtime: {timeout: 45}
redis:
  topology: sentinel
  sentinel: {down_after_ms: 1500, failover_timeout_ms: 6000}
  events:
  - {op: kill, node: primary, at: [2, 4], note: "the primary dies"}
checks:
- id: killed
  type: events
  title: The lab killed the primary while your program ran
  kind: kill
  count: 1
- id: promoted
  type: events
  title: Sentinel promoted a replica
  kind: promoted
  count: {min: 1}
- id: resumed
  type: commands
  title: Your writes resumed on the new primary
  cmd: SET
  node: "~^replica-"
  err: none
  count: {min: 100}
  hint: "`REDIS_URL` names one server, the one that died. Ask Sentinel who the primary is: `Sentinel(...).master_for('lab', ...)` asks again after a connection fails."
- id: acked
  type: report
  title: "Every write you counted as acknowledged is in Redis"
  compare:
    acked: {keys: "order:*", tolerance: 5}
  hint: "Count a write only once `SET` has returned. Retry the same order id after an error, so a retried write lands on the same key."
- id: retried
  type: report
  title: "No order was dropped during the failover (your report says `failed: 0`)"
  json: {failed: 0}
  hint: "A write that fails during the switch is not lost yet: retry the same order id until the new primary answers (a few seconds), and count as `failed` only the orders you gave up on."
- id: exit
  type: exit
  title: The program finished without an error
  hint: "Catch `redis.ConnectionError`, `redis.TimeoutError` and `redis.ReadOnlyError` around each write, sleep a little and try again, for at most a few seconds."
hints:
- "`from redis.sentinel import Sentinel`; `SENTINELS` is `host:port,host:port,...` and `SENTINEL_MASTER` is `lab`."
- "Pass the password twice: `sentinel_kwargs={'password': pw}` for the Sentinels and `password=pw` for the servers."
- "The failover takes a few seconds (1.5 s for Sentinel to agree the primary is down, then the promotion). A retry loop needs to outlast that, not redis-py's default three quick retries."
---

A primary can die at any time. With **Sentinel**, a few watcher processes notice
(`down-after-milliseconds`), agree on it (the quorum), pick the best replica and promote it.
The other replicas follow the new primary. None of that helps a client that connected to
one fixed address: it keeps calling a dead server.

```text
14:02:11.120  SET order:181 -> OK            (primary)
14:02:11.141  SET order:182 -> ConnectionError
              ... 1.5 s: Sentinels mark the primary down, elect a leader, promote replica-2
14:02:13.402  SET order:182 -> OK            (replica-2, now the primary)
```

A Sentinel-aware client asks the Sentinels for the primary's address, and asks again when a
connection breaks. In redis-py:

```python
from redis.sentinel import Sentinel

sentinel = Sentinel(
    [("10.0.0.5", 26379), ...],
    sentinel_kwargs={"password": pw},   # the Sentinels' password
    socket_timeout=0.5,
)
r = sentinel.master_for("lab", password=pw, socket_timeout=0.5)
```

The pool behind `r` rediscovers the primary on reconnect. Your code still sees errors
during the switch, and decides what to do with them.

| Environment variable | What it is |
|---|---|
| `SENTINELS` | the three Sentinels, `host:port,...` |
| `SENTINEL_MASTER` | the name they monitor (`lab`) |
| `REDIS_PASSWORD` | the password for servers and Sentinels |
| `REDIS_URL` | the primary at the start of the run |

### The task

`main.py` writes an order every 20 ms for 12 seconds. Two to four seconds in, the lab kills
the primary. Make the writer survive the failover:

- connect through Sentinel;
- retry each write, with the **same** order id, through the failover (a few seconds), then
  give up on that write;
- count the writes that were acknowledged, and the ones you gave up on, and print one JSON
  line with `acked` and `failed`.

### What to notice in the results

The **Topology** tab shows the killed primary and the replica that took over. In
**Commands**, the Node column switches from `primary` to a replica part-way through.
Compare `acked` with the keys in Redis: Redis replication is asynchronous, so a write the
old primary acknowledged in its last few milliseconds may never have reached the replica.
Within this lab that loss is a handful of writes at most; in **Split brain** it is much
larger.
