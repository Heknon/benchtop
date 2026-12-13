# Subject adapter: Redis 8.2.13 from Python (redis-py 8.2.0)

How learners interact with Redis, what checks read, and which faults lessons and the gigtix
scenario inject. Engine: `server/benchtop/engines/redis/`. Sandboxes come from the
**redislab** service (`python -m benchtop redislab`, `server/benchtop/engines/redis/lab.py`).

## Learner outputs

| Lesson kind | Learner submits | Language / format | Entry point | Merged with |
|---|---|---|---|---|
| code | a program | Python 3.13, redis-py 8.2 | `main.py` | the lesson's support files (for example `eventdb.py`, the slow "database") shipped next to it |
| code with faults | a program, run while the lab injects the lesson's faults (`redis.events`); these lessons are kind `code`, because the platform's `experiment` kind is a quiz-graded drill on the shared scenario | Python 3.13, redis-py 8.2 | `main.py` | support files, as for code |
| config | Redis directives | `redis.conf` syntax, one directive per line, from an allowlist (`maxmemory-policy`, `maxmemory-samples`, `appendonly`, `appendfsync`, `save`, `min-replicas-to-write`, `min-replicas-max-lag`, `notify-keyspace-events`, `lazyfree-lazy-user-del`, `busy-reply-threshold`, `cluster-require-full-coverage`, `cluster-allow-reads-when-down`) | `redis.conf` | the lab's base configuration; the lesson's own program (`workload.py`) is what runs |
| quiz | answers | none: graded from the answer key | none | none |
| incident | answers, plus evidence: a read-only Redis command against gigtix or a MetricsQL query | text | none | none |

## Execution

| Kind | Command | Environment | Sandbox and limits | Timeout |
|---|---|---|---|---|
| code | `python main.py` through the platform runner (`server/benchtop/runner.py`), locally or in the runner service | `REDIS_URL` (the primary's tap, password included), `REDIS_HOST`, `REDIS_PORT`, `REDIS_PASSWORD`; by topology `REDIS_REPLICA_URL`, `SENTINELS` (`host:port,...`) and `SENTINEL_MASTER=lab`, `REDIS_CLUSTER_URL` and `REDIS_CLUSTER_NODES`, `SITE_A_URL` and `SITE_B_URL`; the lesson's `runtime.env`; `BENCHTOP_RUN_ID` | the runner's throwaway directory and limits (`runtime.memory_mb`, default 512); the program reaches only its own sandbox's tap ports | `runtime.timeout`, default 30 s |
| config | the learner's directives are checked against the allowlist and written into the sandbox's configuration before the servers start; then `python workload.py` runs as above | as above | as above | as above |
| quiz, incident | none | none | none | none |

**Setup before the run** (front matter `redis:`): `topology` (`standalone`, `replicated`,
`sentinel`, `cluster`, `sites`), `replicas`, `config` (directives for every node),
`modules: true` (JSON, Search, Bloom, TimeSeries), `seed` (keys and values, generated hashes,
streams with groups and pending entries, big keys, Lua scripts loaded), `sites`
(`mode: replica | active`, `delay_ms`, `counters: merge | lww`), `cluster` and `sentinel`
options. Seeding happens through the admin connection, so it never appears in the run's records.

**Faults during the run** (`redis.events`): each event has an `op` and its arguments, and a
trigger: `at: [lo, hi]` seconds after the program's first command (randomised within the
range, so a program cannot sleep past it), or `after: {cmd, nth}` (fires when the tap has seen
the nth matching command). Ops: `delay`, `delay internal`, `hold` (a command executes but its
reply is held back), `debug_sleep`, `pause`/`resume` (SIGSTOP/SIGCONT), `kill`/`start`,
`cut`, `isolate` (internal links only), `heal`, `failover`, `migrate_begin`/`migrate_keys`/
`migrate_end`, `wan` (`delay_ms`, `cut`), `config`.

**Collect after the run:** wait `redis.settle_s` (default 0.3 s; longer when a lesson grades
what happens after healing: demotion, sync-agent convergence), then run every check.

## Observable state

| Source | Read by | Latency | Attribution |
|---|---|---|---|
| Commands the program sent | the command tap in front of every node (`server/benchtop/engines/redis/tap.py`): command, first arguments, connection, client name, round trip (batch), reply size, error, held replies; the lab serves them at `GET /sandboxes/{id}/records` | immediate | one sandbox per run; Redis's own links (replication, Sentinel) are excluded |
| Connections | the tap's connection list: opened, closed, client name and library | immediate | per sandbox |
| Keys, values, TTLs, types, encodings | direct admin connections to each node's real port (not through the tap): GET, HGETALL, TTL, PTTL, TYPE, OBJECT ENCODING, MEMORY USAGE, SCAN | immediate | per sandbox |
| Server state | INFO (memory, stats, replication, persistence, clients), CONFIG GET, SLOWLOG GET, XPENDING, XINFO, CLUSTER INFO/SLOTS, SENTINEL commands | immediate | per sandbox |
| Lab events | the sandbox's event log: faults applied, failovers, promotions, sync-agent conflicts | immediate | per sandbox |
| Program output | runner stdout, stderr, exit code, duration | at exit | the run |
| Scenario metrics | gigtix's `/metrics` and its Redis exporter, scraped by VictoriaMetrics | 15 s | the gigtix instance |

## Check types

| Type | Parameters | Passes when | Failure message example |
|---|---|---|---|
| keys | `pattern`, `count`, `key_type`, `ttl: {min, max}`, `no_ttl: false`, `encoding`, `absent`, `node` | the keys matching the pattern meet every condition | "4 of 20 `cache:*` keys have no TTL (TTL −1): cache:event:3, cache:event:7, ..." |
| value | `key`, `equals`, `range`, `contains`, `field` (hash field), `json_path`, `members` (set/zset, ordered or not), `node` | the stored value matches | "tickets:sold is 1312; 2000 tickets were sold" |
| commands | `cmd`, `args` (prefix list or regex), `client` (connection name), `node` (a name or `~regex`), `count`, `err` (regex or `none`), `held` | the tap's records match | "your program sent KEYS 3 times; use SCAN" |
| round_trips | `max`, `min`, `client` | the program's commands arrived in a number of round trips within range | "200 commands in 200 round trips; pipeline them" |
| connections | `max`, `min`, `client` | connections the program opened are within range | "50 requests opened 50 connections; share one client" |
| info | `node`, `section`, `field`, `equals`, `range` | an INFO field matches | "evicted_keys is 0: nothing was evicted" |
| config | `node`, `key`, `equals` | CONFIG GET returns the value (secondary to a behavioural check) | "maxmemory-policy is allkeys-lru" |
| stream | `key`, `group`, `length`, `pending`, `consumers`, `delivered_max` | XLEN, XPENDING and XINFO match | "orders/mailer has 5 pending entries, idle 9 s, owned by worker-1" |
| slowlog | `node`, `cmd`, `count`, `max_us` | SLOWLOG entries since the run started match | "HGETALL big:tickets took 13,858 µs" |
| events | `kind`, `count` | the lab event log matches (for example a failover happened) | "no failover happened during the run" |
| report | `json` (fields the program printed as JSON on one line), `compare` (each field against an observation: a key count, a value, a command count) | the program's report matches what the checker observes | "you report lost=12; 15 payments are missing from site B" |
| output | `contains`, `regex`, `json` | stdout matches | "no line matches seat=<number> holder=<id>" |
| exit | none | the program exited 0 | "the program exited 1: redis.exceptions.ReadOnlyError" |
| duration | `max_s` | the run finished within the limit | "the page took 3.1 s; at most 0.5 s expected" |

## Scenario

- **Components:** `gigtix` (`scenarios/gigtix/app.py`), one process running a Redis topology
  of its own (a primary, a replica and three Sentinels, built with the lab's `Sandbox` class, so
  the same taps and faults apply) and seven services: `web` (event pages cached with
  cache-aside over `eventdb`, sessions with a 30-minute TTL), `holds` (seat holds with
  owner-token locks), `checkout` (orders appended to the `orders` stream, payments recorded in
  `payments`), `mailer` (a consumer group of two workers sending confirmations), `trending`
  (a sorted-set leaderboard), `reports` (an admin job every 2 minutes) and `eventdb` (an
  in-process database with 40–80 ms queries). All services connect through Sentinel.
- **Background traffic:** about 30 page views a second across 40 events, 4 logins a second,
  1 checkout a second; the load generator is part of the app.
- **Reset:** `POST /_chaos {"reset": true}`: stop every fault (taps healed, held replies
  cleared, paused processes resumed, killed nodes restarted); restore the configuration
  (`maxmemory 48mb`, `maxmemory-policy volatile-lru`, `min-replicas-to-write 0`); make the
  original primary the primary again (Sentinel failover if needed) and wait until both Sentinels'
  `get-master-addr-by-name` agree and the replica's link is up; restart both mailer workers and
  claim their pending entries; restore the reports job, cache TTL jitter and lock TTL; flush
  `page:*`; re-seed events and seats; then verify: PING every node, a page view, a login, a
  checkout that reaches `mailer`. Each step reports `ok: false` with the step that failed.

## Fault catalogue

| Fault | Parameters | Injected by | Removed by | Time limit | Evidence |
|---|---|---|---|---|---|
| `eviction-allkeys` | none | gigtix chaos `{"eviction_allkeys": true}`: CONFIG SET `maxmemory-policy allkeys-lru` and `web` caches pages without the size cap | reset: policy and cap restored | the fault TTL (lessons), the incident's end (drills) | `metric:redis_evicted_keys_total` rises; `metric:gigtix_web_session_misses_total`; `CONFIG GET maxmemory-policy` |
| `ttl-sync` | `ttl_s` (default 120) | `web` chaos `{"ttl_sync": true}`: pages cached "until the next refresh", so every page expires on the same `ttl_s` boundary; no jitter, no rebuild lock | reset: jitter and rebuild lock back, `page:*` flushed | as above | `metric:gigtix_eventdb_queries_total` spikes every TTL; identical `TTL page:*` |
| `payment-slow` | `ms` (default 6000) | `checkout` chaos `{"payment_slow_ms": 6000}` while holds keep a 5 s lock TTL | reset | as above | `metric:gigtix_checkout_duration_seconds`; `metric:gigtix_holds_lock_lost_total`; two orders for one seat |
| `mailer-crash` | none | `mailer` chaos `{"crash": "worker-1"}`: the worker stops after reading a batch and is not restarted; the other only reads `>` | reset: worker restarted, pending claimed | as above | `XPENDING orders mailer` idle entries; `metric:redis_stream_pending` |
| `report-job` | `every_s` (default 60) | `reports` chaos `{"heavy": true}`: KEYS over the keyspace and HGETALL on a 100k-field hash | reset: SCAN-based job, big hash removed | as above | `SLOWLOG GET`; `metric:gigtix_redis_command_duration_seconds` p99 for every service |
| `primary-partition` | `for_s` (default 20) | lab `isolate` on the primary's tap (internal links only), healed after `for_s` | reset: healed, original primary restored | `for_s`, then the incident's end | Sentinel `+switch-master`; old primary demoted on healing; `metric:gigtix_bookings_total` gap |
| `redis-stall` | `ms` (default 700), `count` | lab `hold` on the primary for `checkout`'s `XADD payments` commands, with checkout's client on redis-py's default retries | reset: holds cleared | the fault TTL / incident's end | duplicate `capture` entries per order in `payments`; `metric:gigtix_checkout_redis_retries_total` |

Lesson faults are lab ops on the run's own sandbox (`redis.events`) and end with the run.

Each fault acts on what is already running: `eviction-allkeys` and the config changes are
CONFIG SET at runtime (read on every eviction cycle); `ttl-sync` applies to pages rebuilt from
then on and flushes the current ones so they are rebuilt together; `mailer-crash` stops the
running worker; `redis-stall` matches commands on existing connections. Faults spare the
platform: gigtix's exporter reads INFO over its own connection to the real port, never through
the tap, and isolation drops only Redis's internal links. Intensity: `payment-slow` exceeds the
lock TTL by about a second, so seats are double-sold a few times a minute rather than every
order failing.

## Isolation

- **Per run:** a sandbox of its own `redis-server` (and `redis-sentinel`) processes with a random
  password, its own ports and data directory, created on demand (0.03 s standalone, about 2 s
  for Sentinel and cluster). At most `BENCHTOP_REDISLAB_PER_OWNER` (2) sandboxes per learner
  (the oldest is destroyed) and `BENCHTOP_REDISLAB_MAX` (60) in all; idle sandboxes are destroyed
  after `BENCHTOP_REDISLAB_IDLE_S` (20 minutes). Each node has `maxmemory 64mb` unless the
  lesson sets less.
- **Shared on purpose:** the gigtix scenario, with faults that expire after the course's fault
  TTL; drills take the scenario lock.
- **Controller operations:** create and destroy a sandbox, start, kill, pause and resume a
  server process, and the tap faults. All of them are process signals and proxy settings inside
  the redislab service, identical under Docker Compose and on OpenShift; there is no Docker or
  Kubernetes driver because no operation touches a container. On Kubernetes, redislab is one pod
  behind a headless Service, so runner pods reach any of its sandbox ports by the pod's address.

## Spike

Command:

```text
cd courses/redis/docs/evidence && python3 engine_spike.py
```

Output:

```text
run 1: from_url client, with the fault: 
  program exit / last line: (1, 'redis.exceptions.TimeoutError: Timeout reading from 127.0.0.1:21000')
  INCR commands in the tap (observable 1): 1
  orders:count in Redis (observable 2): 1
run 2: Redis() client, with the fault: 
  program exit / last line: (0, 'orders:count -> 2')
  INCR commands in the tap (observable 1): 2
  orders:count in Redis (observable 2): 2
reset (sandbox destroyed); run 3: Redis() client, no fault: 
  program exit / last line: (0, 'orders:count -> 1')
  INCR commands in the tap (observable 1): 1
  orders:count in Redis (observable 2): 1
connection retries, Redis() / Redis.from_url(): (10, 0)
```

The spike runs a learner program through the platform runner against a fresh sandbox, reads
the run through the tap (commands) and through Redis (the counter), injects a fault triggered
by the program's own command (the first INCRBY executes but its reply is held 600 ms), and
shows the evidence disappear with a new sandbox. A first version fired `DEBUG SLEEP` on a
timer and missed the command in most runs, which is why experiments trigger faults on
commands (`after:`) as well as on time.

It also surfaced a version-specific trap the course teaches in `redis-production/timeouts`:
in redis-py 8.2.0 a client built with `Redis(...)` gets `Retry(10)` and resends the timed-out
INCR (the counter reaches 2 although the program called INCR once), while a client built with
`Redis.from_url(...)` gets connections with no retries (`target/redis-py/redis/connection.py:1164`)
and raises `TimeoutError` although the INCR ran.
