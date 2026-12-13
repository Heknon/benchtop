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

When site A dies, a client built from `SITE_A_URL` keeps calling a dead address. Every write
fails until someone changes the configuration and restarts the service. Sentinel solves that
inside one site; between sites, redis-py 8.2 has a client that knows about both:
**`MultiDBClient`**.

You give it a list of databases, each with a weight. It sends every command to the
**active** one, the healthy database with the highest weight, and checks the others in the
background:

```python
from redis.multidb.client import MultiDBClient
from redis.multidb.config import DatabaseConfig, MultiDbConfig

kw = {"socket_timeout": 0.3, "socket_connect_timeout": 0.3,
      "decode_responses": True}
client = MultiDBClient(MultiDbConfig(
    databases_config=[
        DatabaseConfig(from_url=os.environ["SITE_A_URL"],
                       weight=1.0, client_kwargs=dict(kw)),
        DatabaseConfig(from_url=os.environ["SITE_B_URL"],
                       weight=0.5, client_kwargs=dict(kw)),
    ],
    health_check_interval=0.5,
))
client.set("order:1", "paid")  # site A, while it is healthy
```

| Setting | What it does | Default |
|---|---|---|
| `weight` | which healthy database is active: the highest weight wins | 1.0 |
| `health_check_interval` | seconds between health checks (a `PING`, 3 probes) on every database | 5 |
| `command_retry` | retries a failed command, choosing the active database again each time | 10 retries, backoff up to 1 s |
| `auto_fallback_interval` | seconds after which the client moves back to a higher-weight database that is healthy again; 0 or less turns it off | 120 |

Each database has a circuit breaker. A failed health check, or too many failed commands in
a short window, opens it, and the next command goes to the next database by weight. Your
code sees a slower command, not an error, as long as the switch fits in `command_retry`.
redis-py marks the class experimental and warns about it when you create one.

`MultiDBClient` was built for deployments where every database takes writes (Redis
Enterprise Active-Active, which the next lessons simulate). With open-source Redis, site B
is a **replica**. The client fails over to it, and the first write gets
`READONLY You can't write against a read only replica`:

```text
t=3.3 s  site A dies
t=4.4 s  health check fails; site A's circuit opens;
         site B is now the active database
t=4.4 s  SET order:118 -> ReadOnlyError
         (site B is still a replica)
         ... until someone runs REPLICAOF NO ONE on site B
```

The client moved; the database did not. Somebody has to promote site B, exactly once.

| Environment variable | What it is |
|---|---|
| `SITE_A_URL` | site A, the primary at the start of the run |
| `SITE_B_URL` | site B, a replica of site A over a 50 ms WAN |

### The task

`main.py` writes an order every 25 ms for 10 seconds through a client that only knows site
A. Two to four seconds in, the lab kills site A. Make the writes carry on:

- build one `MultiDBClient` over both sites, site A preferred;
- when a write is refused with `ReadOnlyError`, promote site B (after checking from site B
  that its link to site A is down) and retry the same order;
- print one JSON line with `acked`, the orders whose `set` returned.

In this lab your program plays the operator too. In production the promotion is one
decision taken once, by a person or an orchestrator, after confirming site A is gone; a
fleet of clients that each promote on their first error will do it when site A is only
unreachable from some of them.

## Common traps

- **Expecting the client to promote.** It changes where commands go; it never sends
  `REPLICAOF NO ONE`.
- **Leaving automatic fallback on.** After `auto_fallback_interval` the client moves back to
  site A if site A answers health checks again. If site A comes back as a primary with its
  old data, your writes now go to two diverging primaries. Turn it off, or remove site A
  from the client, until site A has rejoined as a replica of site B.
- **Default timeouts.** A dead process refuses connections at once, as in this run. A site
  cut off by the network does not answer at all: with redis-py's 5 s socket timeouts and a
  5 s health check interval, each request then hangs for seconds before the client notices.

## Try it

Replace the client with a `MultiDBClient`, add the promotion step to the retry loop, and run.

### What to look for

In **Commands**, `PING` rows reach `site-b` from the start: those are the health checks.
After the kill, the `SET order:*` rows move from `site-a` to `site-b`, with one or a few
`READONLY` errors before the promotion. On this lab the gap between the kill and the first
accepted write on site B is a second or two. Remove the promotion and run again: the
client still moves to site B, and every write after that is refused.
