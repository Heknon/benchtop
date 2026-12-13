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

Your order service is writing 50 orders a second when the primary's VM vanishes. Even with
Sentinel monitoring the cluster, failover is not instantaneous: every open TCP socket to
the dead primary breaks right away, and several seconds pass before a new primary is ready
to accept writes.

## What happens during a Sentinel failover

When a primary stops responding, three things happen in sequence before writes can resume:

1. **Detection (`down-after-milliseconds`).** Each Sentinel pings the primary; after 1.5 s
   of silence (in this lab), it marks the primary subjectively down (`SDOWN`).
2. **Quorum and election.** Once a quorum of Sentinels agrees (`ODOWN`), they elect one
   Sentinel as leader by majority vote.
3. **Promotion.** The leader picks the best replica (preferring the one with the highest
   replication offset), promotes it with `REPLICAOF NO ONE`, and points the remaining
   replicas at it.

```text
14:02:11.120  SET order:181 -> OK            (primary)
14:02:11.141  primary killed
14:02:11.160  SET order:182 -> ConnectionError
              ... ~1.5 s: SDOWN -> ODOWN -> promote replica-2
14:02:13.402  SET order:182 -> OK            (replica-2)
```

## Retrying through the failover window

`SentinelConnectionPool` automatically queries Sentinel for the new primary address when
it opens a fresh connection after a failure. What it does **not** do is hide a 2-to-4-second
outage inside a single `r.set(...)` call.

During the switch, your code will see transient `ConnectionError`, `TimeoutError`, or
`ReadOnlyError` (if a request hits a demoted node or a replica mid-promotion). Wrap each
write in a **bounded retry loop** that sleeps briefly and retries the **same** order key
until either the new primary acknowledges it or a deadline expires:

```python
RETRYABLE = (redis.ConnectionError, redis.TimeoutError, redis.ReadOnlyError)

def write_order(r, key: str, timeout_s: float = 8.0) -> bool:
    deadline = time.time() + timeout_s
    while True:
        try:
            r.set(key, "paid")
            return True
        except RETRYABLE:
            if time.time() > deadline:
                return False
            time.sleep(0.2)
```

Retrying the same key (`order:182`) keeps the operation idempotent: if the first attempt
timed out after the dead primary dropped off, the retry lands cleanly on the new primary
without creating duplicate orders or leaving gaps.

> [!NOTE]
> Even with clean retries, compare your `acked` count against the `order:*` keys in Redis
> afterward. Because replication is asynchronous, a few writes acknowledged in the final
> milliseconds before the crash may never have reached the promoted replica.

| Environment variable | What it is |
|---|---|
| `SENTINELS` | comma-separated Sentinel addresses (`host:port,...`) |
| `SENTINEL_MASTER` | service name the Sentinels monitor (`lab`) |
| `REDIS_PASSWORD` | password for both the Redis servers and the Sentinels |
| `REDIS_URL` | the primary at startup (used by the starter only) |

## Common traps

- **Staying on `REDIS_URL`.** A fixed URL never asks Sentinel where the new primary moved;
  every retry keeps hitting a dead socket.
- **Relying on default quick retries.** Three immediate retries finish in milliseconds,
  long before Sentinel's 1.5 s `down-after-milliseconds` timer even fires.
- **Counting a write as `acked` before `SET` returns.** Only increment `acked` after
  `r.set(...)` succeeds, and only increment `failed` if the retry deadline expires.
- **Retrying forever.** Always bound your retry loop so a genuinely dead cluster fails
  cleanly instead of hanging worker threads indefinitely.

## Try it

`main.py` writes an order (`order:0`, `order:1`, ...) every 20 ms for 12 seconds. Between
2 and 4 seconds into the run, the lab kills the primary.

1. Run the starter first to see it crash as soon as the primary dies.
2. Replace `redis.Redis.from_url(...)` with `Sentinel(...).master_for(...)` using
   `SENTINELS`, `SENTINEL_MASTER`, and `REDIS_PASSWORD` (in both `sentinel_kwargs` and
   `master_for`).
3. Wrap each `r.set(f"order:{i}", "paid")` in a bounded retry loop (e.g., 8 seconds,
   sleeping 0.2 s between attempts) catching `ConnectionError`, `TimeoutError`, and
   `ReadOnlyError`.
4. Track `acked` and `failed` and print one JSON line: `{"acked": ..., "failed": ...}`.

### What to look for

In the **Topology** tab, you will see the killed `primary` and the replica Sentinel
promoted. In the **Commands** tab, the **Node** column flips from `primary` to `replica-*`
part-way through, with a brief burst of errors during the failover window and `failed: 0`
in your final report. In **Split brain**, you will face a harder failure: a primary that
stays alive while partitioned from the rest of the cluster.
