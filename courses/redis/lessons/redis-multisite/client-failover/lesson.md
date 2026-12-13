---
title: Failing over from the client
summary: Give one client both sites with redis-py's MultiDBClient so it moves to site B when site A dies, then promote site B so writes are accepted there.
kind: code
minutes: 10
stage: failure
concepts: [client-failover]
assumes: [Losing a region]
sources:
- "target/redis-py/redis/multidb/client.py#MultiDBClient"
- "target/redis-py/redis/multidb/config.py#MultiDbConfig"
- "docs/evidence/extras.py"
runtime: {timeout: 45}
redis:
  topology: sites
  sites: {mode: replica, delay_ms: 50}
  events:
  - {op: kill, node: site-a, at: [2, 4], note: "site A dies"}
checks:
- id: killed
  type: events
  title: Site A died while your program ran
  kind: kill
  count: 1
- id: health
  type: commands
  title: Your client health-checked site B before it needed it
  cmd: PING
  node: site-b
  count: {min: 2}
  hint: "A client that only knows `SITE_A_URL` has nowhere to go. `MultiDBClient` takes both sites and PINGs each one every `health_check_interval` seconds."
- id: resumed
  type: commands
  title: Orders were written to site B after site A died
  cmd: SET
  args: ["~^order:"]
  node: site-b
  err: none
  count: {min: 50}
  hint: "Once the client has moved to site B, every write fails until site B is a primary."
- id: readonly
  type: commands
  title: Site B refused only a few writes before it was promoted
  cmd: SET
  node: site-b
  err: READONLY
  count: {max: 10}
  hint: "`ReadOnlyError` means the client reached site B and site B is still a replica. That is the moment to run the promotion step, once."
- id: acked
  type: report
  title: "Every order you counted as acknowledged is in site B"
  compare:
    acked: {keys: "order:*", node: site-b, tolerance: 5}
  hint: "Count an order only when `set` returned, and retry a failed order with the same id so a retry overwrites rather than adds."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`from redis.multidb.client import MultiDBClient` and `from redis.multidb.config import DatabaseConfig, MultiDbConfig`. Give site A the higher `weight`."
- "Pass `socket_timeout` and `socket_connect_timeout` in each `DatabaseConfig(client_kwargs=...)`, and a short `health_check_interval`, or the client takes seconds to notice."
- "On `redis.ReadOnlyError`, check from a plain client on `SITE_B_URL` that its `master_link_status` is `down`, send `replicaof('NO', 'ONE')`, and retry the order."
---

Promoting site B only fixes half of an outage. Every application server wired directly to `SITE_A_URL` keeps hammering a dead address until someone updates configuration and restarts the fleet. Inside a single region, Sentinel handles discovery; across two regions without a third-site Sentinel quorum, the client itself needs to know about both endpoints.

`redis-py` 8.2 ships **`MultiDBClient`** for exactly this job. You give it a ranked list of databases, each with a `weight`. Every command goes to the **active** database — the healthy entry with the highest weight — while background threads health-check all configured databases with `PING`:

```python
from redis.multidb.client import MultiDBClient
from redis.multidb.config import DatabaseConfig, MultiDbConfig

kw = {
    "socket_timeout": 0.3,
    "socket_connect_timeout": 0.3,
    "decode_responses": True,
}
client = MultiDBClient(MultiDbConfig(
    databases_config=[
        DatabaseConfig(
            from_url=os.environ["SITE_A_URL"],
            weight=1.0,
            client_kwargs=dict(kw),
        ),
        DatabaseConfig(
            from_url=os.environ["SITE_B_URL"],
            weight=0.5,
            client_kwargs=dict(kw),
        ),
    ],
    health_check_interval=0.5,
    auto_fallback_interval=-1,
))
client.set("order:1", "paid")  # routed to site A while healthy
```

| Setting | What it does | Default |
|---|---|---|
| `weight` | Priority among healthy databases; highest weight is active | `1.0` |
| `health_check_interval` | Seconds between background `PING` checks (3 probes per check) | `5` |
| `command_retry` | Retries a failed command, re-selecting the active database each time | 10 retries, backoff up to 1 s |
| `auto_fallback_interval` | Seconds before moving back to a higher-weight database once healthy again; `<= 0` disables it | `120` |

Each database sits behind a **circuit breaker**. When background health checks fail — or too many commands error in a short window — the circuit opens and `MultiDBClient` routes subsequent commands to the next healthy database by weight. As long as the switch finishes within `command_retry`, the caller sees a brief latency spike instead of an unhandled failure. (Note that `redis-py` marks `MultiDBClient` experimental and emits a warning on instantiation.)

## Why client failover alone hits `ReadOnlyError`

`MultiDBClient` was originally built for multi-primary deployments (such as Redis Enterprise Active-Active, which the next lessons simulate), where every configured database accepts writes at all times.

Against an open-source primary-and-replica pair, switching the client is not enough. The circuit breaker moves traffic to site B, which is healthy and answering `PING` — but site B is still a **read-only replica**. The very first write that lands on site B fails immediately with `READONLY You can't write against a read only replica`:

```text
t=3.3 s  site A dies
t=4.4 s  health check fails -> site A circuit opens
         MultiDBClient switches active database to site B
t=4.4 s  SET order:118 -> ReadOnlyError (still a replica!)
         operator runs REPLICAOF NO ONE on site B
t=4.5 s  SET order:118 (retry) -> OK on site B
```

Client failover changes *where commands go*; database failover changes *which node may accept writes*. Someone still has to verify site A is unreachable and promote site B exactly once.

> [!NOTE]
> In this lab your script plays both the application client and the failover operator. In production, never let a fleet of app servers auto-promote on `ReadOnlyError` — if site A is only unreachable from one AZ, a single server promoting site B creates split-brain. Promotion belongs to one coordinated operator or orchestrator after confirming site A is down.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | Site A, the primary at the start of the run |
| `SITE_B_URL` | Site B, a replica of site A over a 50 ms WAN |

## Try it

`main.py` writes an order (`SET order:N paid`) every 25 ms for 10 seconds using a plain `redis.Redis` client pinned to `SITE_A_URL`. Two to four seconds into the run, site A is killed.

Update `main.py` so orders continue writing after site A dies:

1. Replace the single client with a `MultiDBClient` configured with both `SITE_A_URL` (higher weight) and `SITE_B_URL` (lower weight), short socket timeouts, a short `health_check_interval`, and `auto_fallback_interval=-1`.
2. In the retry loop, catch `redis.ReadOnlyError`. On the first one, connect to `SITE_B_URL` directly, verify `info("replication")["master_link_status"] == "down"`, promote site B with `replicaof("NO", "ONE")`, and retry the same order id.
3. Keep the final JSON line reporting `acked` (only incremented when `client.set(...)` succeeds) and `errors`.

### What to look for

In **Commands**, `PING` rows should appear on `site-b` right from the start — that is `MultiDBClient` verifying the standby is healthy before it is needed. After site A is killed, `SET order:*` commands shift to `site-b`, producing one or a few `READONLY` errors before your promotion runs, and then succeeding cleanly for the rest of the 10-second run.

The failover gap between site A dying and the first accepted write on site B is typically 1 to 2 seconds. Try commenting out the `replicaof("NO", "ONE")` call and running once more: the client still fails over to site B, proving that routing succeeded, while every subsequent write fails with `ReadOnlyError`.

## Common traps

- **Expecting `MultiDBClient` to promote the replica.** It only manages client routing and circuit breakers; it never issues `REPLICAOF NO ONE`.
- **Leaving `auto_fallback_interval` at its 120-second default.** If site A comes back online as its old primary with stale data, automatic fallback sends traffic right back to it, splitting writes across two diverging primaries. Set `auto_fallback_interval=-1` (or remove site A from the config) until site A has been re-attached as a replica of site B.
- **Keeping default 5-second timeouts and health-check intervals.** A killed process refuses TCP connections immediately, but a blackholed region drops packets silently. With 5-second socket timeouts and a 5-second health check interval, requests stall for many seconds before the circuit breaker trips.

