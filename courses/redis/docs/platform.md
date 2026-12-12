# Platform: Redis 8.2 for developers and architects

## Decision

The course runs on Benchtop's shared platform: the catalog, the React UI, the runner,
accounts and progress, quizzes, query lessons, and the drills engine that runs incidents.
What is new is a **Redis engine** (`server/benchtop/engines/redis/`) and a **lab service**
that owns real Redis processes:

- **redislab** (`python -m benchtop redislab`, `lab.py`) starts a sandbox per run: real
  `redis-server` and `redis-sentinel` 8.2.13 processes in the shape the lesson asks for
  (standalone, primary and replicas, Sentinel, a six-node Cluster, or two sites with a
  WAN link or a simulated active-active sync agent). Nodes are child processes, so the
  same code runs under Compose and on OpenShift: no Docker socket, no Kubernetes API, no
  controller RBAC.
- **A RESP tap in front of every node** (`tap.py`) records each command a program sends
  (connection, round trip, reply or error, client name) and is where network faults are
  applied: cut, isolate (internal links only), delay, and `hold` (the command runs, its
  reply is held back, for timeouts and retries). Learner code only ever gets tap ports.
- **Faults during a run** (`redis.events` in a lesson) are lab operations fired at a
  randomised time after the program's first command, or right after a matching command
  (`after: {cmd, nth, args, client}`), so they land at the moment a lesson is about.
- **Checks observe, they don't trust** (`checks.py`): they read the sandbox's nodes
  directly on their real ports (keys, values, INFO, CONFIG, streams, SLOWLOG), read the
  tap's records, and read the lab's event log. A program's own claims are only graded by
  `report` checks, which compare what it printed with what Redis or the tap saw.
- **gigtix** (`scenarios/gigtix/app.py`), the incidents' ticketing site, embeds the same
  `Lab` class in its own process, so its Redis (a primary, a replica, three Sentinels)
  takes the same faults.

The Python client is redis-py 8.2.0 with the `circuit-breaker` extra (for
`MultiDBClient` in the multisite track), pinned in `server/requirements.txt`.

## Start

```bash
./benchtop up                 # includes redislab, gigtix, VictoriaMetrics and Grafana
open http://localhost:8000    # the course
```

Grafana (`http://localhost:3000`) has the *gigtix* dashboard in the **Redis** folder.
Working on lessons without Docker needs only the Redis 8.2 binaries:

```bash
cd server
BENCHTOP_COURSES=redis BENCHTOP_RELOAD=true BENCHTOP_REDISLAB_URL=embedded \
  BENCHTOP_REDIS_BIN_DIR=/opt/redis-8.2.13/bin BENCHTOP_REDIS_MODULES_DIR=/opt/redis-8.2.13/modules \
  python3 -m benchtop api
```

`embedded` runs the lab inside the API process. gigtix runs on its own with
`python3 courses/redis/scenarios/gigtix/app.py` (the same two `BENCHTOP_REDIS_*_DIR`
variables, and `BENCHTOP_REDISLAB_PORTS`/`_NODE_PORTS` set to ranges the API's lab is not using).

Optional components: none. VictoriaMetrics is the only backend; gigtix can be turned off
with `courses.redis.gigtix.enabled=false` (Helm), which leaves the incidents without a scenario.

## Content

| Folder | Holds |
|---|---|
| `courses/redis/lessons/redis-foundations/` | keys and expiry, SCAN, one client per process, pipelines, atomic commands |
| `courses/redis/lessons/redis-data/` | hashes, sorted sets, reliable queues, streams and consumer groups, pub/sub, JSON, search, vectors, probabilistic types |
| `courses/redis/lessons/redis-patterns/` | cache-aside and stampedes, invalidation, rate limiters, locks with fencing, idempotency, transactions, Lua and functions |
| `courses/redis/lessons/redis-production/` | eviction, big keys, persistence, timeouts and retries, pools, ACL users |
| `courses/redis/lessons/redis-scale/` | replication and stale reads, WAIT, Sentinel failover, split brain, Cluster slots, hash tags, redirects, resharding |
| `courses/redis/lessons/redis-multisite/` | cross-region replicas, client-side failover, active-active locks and counters (simulated), choosing a topology |
| `courses/redis/lessons/redis-incidents/` | seven capstone incidents on gigtix |
| `courses/redis/scenarios/gigtix/` | the ticketing site: web, eventdb, holds, checkout, mailer, trending, reports, and its Redis |
| `courses/redis/backends/victoriametrics/` | the metrics backend, its adapter and the gigtix dashboard |
| `server/benchtop/engines/redis/` | the engine (`__init__.py`), the lab and its HTTP API (`lab.py`), the tap (`tap.py`), the lab client (`labclient.py`), runs (`store.py`), checks (`checks.py`) and the incidents' console (`console.py`) |
| `web/src/engines/redis/` | the workbench (Console, Commands, Keys, Topology, Environment), the incident console and the gigtix drawer |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| code | editor + output + every command the program sent (tap) + the keys on each node + the topology and its faults | `keys`, `value`, `commands`, `round_trips`, `connections`, `info`, `config`, `stream`, `slowlog`, `events`, `report`, `output`, `exit`, `duration` |
| code with faults | the same; the Commands tab marks held replies and the faults the lab fired, the Topology tab shows roles changing | the same check types, read after the faults |
| config | an editor for `redis.conf` directives (an allowlist) applied to the run's Redis, then the lesson's workload runs against it | the same check types |
| quiz | multiple choice and free text | answers |
| incident | gigtix with a fault at a random time; Grafana, Explore and a read-only redis-cli on gigtix's Redis | time, diagnosis, and an evidence query against VictoriaMetrics |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| keys, value, stream | what each node holds after the run (cluster reads ask every primary) | `server/benchtop/engines/redis/checks.py` |
| info, config, slowlog | INFO fields, CONFIG GET, SLOWLOG entries since the run started | `checks.py` |
| commands, round_trips, connections | the tap's records: command, arguments, client name, node, error, held reply, round trip | `checks.py`, `tap.py` |
| events | the lab's log: faults applied, failovers, promotions, sync-agent conflicts | `checks.py`, `lab.py` |
| report | a JSON line the program printed, compared with what Redis or the tap observed | `checks.py` |
| output, exit, duration | the program's output, exit code and run time | `checks.py` |

The reference for authors is [`adapter.md`](adapter.md).

## Runner isolation

| Control | Setting |
|---|---|
| User | the runner's unprivileged user, all capabilities dropped; any UID |
| Filesystem | read-only root, a scratch `/tmp` per run |
| Limits | the runner's CPU and memory limits; `runtime.memory_mb` (default 512) and `runtime.timeout` (default 30 s) per lesson |
| Network | the redislab pod's tap ports (21000-23999) and the API's 8000. The sandbox's password is in `REDIS_URL`; other sandboxes have other passwords |
| Credentials | the run's own sandbox password only |

The engine reads the nodes on their real ports (24000-27999), so its checks are not
recorded as the learner's commands. On OpenShift the runner's NetworkPolicy allows only
the tap range. Compose has no NetworkPolicies: there the real ports are reachable from
the runner too, protected by each sandbox's own password (an accepted risk on a lab). The incidents' console is
read-only (no KEYS, FLUSH, CONFIG SET, DEBUG) and capped (LRANGE, ZRANGE, XRANGE).

## Multi-user and deployment

| Requirement | How this course meets it |
|---|---|
| Per-user isolation | each run gets its own sandbox (its own processes, ports, data directory and password); one person keeps at most `BENCHTOP_REDISLAB_PER_OWNER` (2) sandboxes, the oldest goes first; a sandbox is destroyed `BENCHTOP_REDIS_KEEP_S` (300 s) after its run, and the lab reaps sandboxes idle for `BENCHTOP_REDISLAB_IDLE_S`; at most `BENCHTOP_REDISLAB_MAX` (60) at once |
| Shared scenario | one gigtix per deployment; faults go through the platform's scenario API, expire after `BENCHTOP_FAULT_TTL`, and each service's reset restores the healthy configuration and reports each step (`ok: false` names the step that failed); `BENCHTOP_SCENARIO_CONTROL=admins` limits who can inject |
| Controller | none: the lab's operations (kill, start, pause, resume, cut, isolate, delay, hold, heal, failover, slot migration, WAN settings) act on its own child processes and taps |
| Arbitrary UID | redislab and gigtix run from the Benchtop image; their data directories are emptyDirs (`/data`), nothing depends on the user existing |
| Routes | learners open Grafana and Explore through the existing Grafana route (`BENCHTOP_REDIS_GRAFANA_URL`); redislab and gigtix are in-cluster only |
| NetworkPolicies | the runner may reach redislab's tap ports and the API; the API reaches redislab (8090 and node ports) and gigtix (8095); VictoriaMetrics scrapes gigtix |
| Auth | the platform's (LDAP or local accounts); tested with local accounts, two learners at once |
| Recovery | restart redislab (sandboxes are in memory and disposable; runs in flight fail and can be re-run); for gigtix, reset each service from the drawer or restart the pod, which rebuilds its Redis and re-seeds it in about 30 s |

Deployed by `compose.yaml` (`redislab`, `gigtix`) and the Helm chart (`courses.redis.*`
values; redislab has a headless Service so learner code reaches the pod's tap ports).

## Smoke lesson

`redis-foundations/first-keys`: the starter writes nothing, so it fails "`greeting` holds
`hello, redis`" and "`visits` was counted up to 3 with INCR". The solution passes all six
checks. Two learners with their own accounts ran it at the same time
(`PARALLEL=2 scripts/test_lessons.py`): both passed, each in its own sandbox.
