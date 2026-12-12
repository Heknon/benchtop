# Course outline: Redis for the developers and architects who build on it

Built from `docs/concept-map.md`. Every code lesson runs the learner's Python (redis-py
8.2) against real Redis 8.2.13 processes started for that run: one server, a primary with
replicas, Sentinel, a three-shard cluster, or two sites. A command tap stands in front of
every node, so checks grade what the program did (commands, round trips, retries,
redirects) as well as what Redis ended up holding (keys, TTLs, types, encodings, INFO,
pending entries). Experiments add faults while the program runs: a slow link, a stalled
server, a killed primary, a partition, a migrating slot, a cut WAN.

## Tracks

| Track id | Title | For whom | Requires |
|---|---|---|---|
| redis-foundations | Redis from zero | anyone writing code that talks to Redis | none |
| redis-data | Data structures and messaging | developers choosing how to model data, queues and events in Redis | none |
| redis-patterns | Caching, coordination and atomicity | developers building caches, rate limiters, locks and multi-step updates | none |
| redis-production | Memory, durability and clients | developers and architects responsible for a service that depends on Redis | none |
| redis-scale | Replication, Sentinel and Cluster | developers and architects using highly available or sharded Redis | none |
| redis-multisite | Multisite and architecture | architects designing for more than one region | none |
| redis-incidents | Incidents | everyone who gets called when "Redis" misbehaves; the capstone | victoriametrics |

## Lessons

Stage is one of `happy` (use it correctly), `options` (the settings people
use), `failure` (something breaks; fix or diagnose it), `judgment` (when to use
it, when not, what it costs) and `capstone` (incidents). Order lessons by stage.

### Module: redis-foundations/first-steps: Keys, values and expiry

- **Assumes:** Python basics
- **Skip if:** you use SET with EX, know what TTL −1 and −2 mean, and never call KEYS in production

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-foundations/first-keys | Your first keys | code | happy | 6 | keys-strings, decode-responses | nothing | `target/redis/src/t_string.c#setGenericCommand`, `target/redis-py/redis/client.py#Redis` | a program that stores, reads and counts with SET, GET, INCR and SET NX, reading str not bytes | the keys and values in Redis; SET NX in the tap; the program's printed values are str |
| redis-foundations/expiry | Keys that expire | code | happy | 7 | ttl-expiry | Your first keys | `target/redis/src/expire.c#expireGenericCommand` | session keys written with a TTL, and a check of TTL on them | every session key has a TTL in range; SET with EX in the tap (one command, not SET then EXPIRE) |
| redis-foundations/lost-ttl | The TTL that disappeared | code | failure | 8 | ttl-expiry, cache-aside | Keys that expire | `target/redis/src/t_string.c#setGenericCommand`, `docs/evidence/basics.py` | a fix to an updater that rewrites cached values and loses their TTL | no cache key has TTL −1 after the updater runs; values updated |
| redis-foundations/types | One key, two types | code | failure | 8 | data-types-choice, wrongtype, key-naming | Your first keys | `target/redis/src/db.c#typeCommand` | a fix to two code paths that disagree on a key's type, with a key-naming scheme | no WRONGTYPE replies in the tap; each key family has one TYPE |
| redis-foundations/finding-keys | Finding keys without stopping the server | code | failure | 8 | keys-vs-scan, key-naming, slowlog-latency | Your first keys | `target/redis/src/db.c#scanGenericCommand`, `target/redis/src/db.c#keysCommand` | a report that finds every matching key among 200,000 with SCAN | no KEYS in the tap; every match found; nothing new in SLOWLOG |

### Module: redis-foundations/client: Talking to Redis from Python

- **Assumes:** Your first keys
- **Skip if:** your services share one client per process, pipeline batch work and use INCR instead of read-modify-write

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-foundations/shared-client | One client per process | code | happy | 6 | connection-reuse, async-client | Your first keys | `target/redis-py/redis/connection.py#ConnectionPool`, `target/redis-py/redis/asyncio/client.py#Redis` | a request handler that uses one shared client (sync and asyncio) | connections opened in the tap for 50 requests; results correct |
| redis-foundations/round-trips | The page that made 200 round trips | code | failure | 8 | pipelining-rtt | One client per process | `target/redis-py/redis/client.py#Pipeline` | a page renderer rewritten to batch its reads | batches in the tap (few round trips); run time under the limit with a 2 ms link delay |
| redis-foundations/race | The counter that lost updates | code | failure | 8 | atomic-commands | Your first keys | `target/redis/src/t_string.c#incrbyCommand`, `docs/evidence/basics.py` | a ticket counter that stays correct under four concurrent workers | final count equals the number of sales; no GET-then-SET pairs on the counter in the tap |
| redis-foundations/quiz | Redis from zero: check yourself | quiz | judgment | 5 | key-naming, data-types-choice, niche-types | nothing | `target/redis/redis.conf` | answers | the answers |

### Module: redis-data/structures: Hashes, sorted sets and lists

- **Assumes:** Your first keys
- **Skip if:** you model objects as hashes, build leaderboards on sorted sets and run reliable queues with LMOVE

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-data/hashes | Objects as hashes | code | happy | 7 | hashes, hash-field-ttl | Your first keys | `target/redis/src/t_hash.c#hsetCommand`, `target/redis/src/t_hash.c#hexpireGenericCommand` | event records as hashes, a partial update with HINCRBY, and a per-field expiry on a promo code | TYPE hash; field values; a field TTL on the promo field only |
| redis-data/leaderboard | A trending leaderboard | code | happy | 8 | sorted-sets | Objects as hashes | `target/redis/src/t_zset.c#zaddCommand` | a trending-events leaderboard: score on each view, top 10, rank of one event | ZSET contents and order; ZINCRBY in the tap; the printed top 10 matches |
| redis-data/reliable-queue | A queue that survives a crash | code | failure | 9 | lists-queues | Objects as hashes | `target/redis/src/t_list.c#lmoveCommand`, `docs/evidence/extras.py` | a worker that moves jobs to a processing list and a sweeper that recovers them | no job lost when the worker is killed mid-job; LMOVE in the tap |

### Module: redis-data/messaging: Streams and pub/sub

- **Assumes:** Your first keys
- **Skip if:** you run consumer groups, claim stuck entries with XAUTOCLAIM and know what pub/sub drops

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-data/streams | Orders as a stream | code | happy | 8 | streams | Your first keys | `target/redis/src/t_stream.c#xaddCommand`, `target/redis/src/t_stream.c#xtrimCommand` | a producer that appends orders with a length cap, and a reader that follows new ones | stream length and fields; XADD with MAXLEN in the tap |
| redis-data/consumer-groups | Consumer groups and acknowledgements | code | options | 10 | consumer-groups | Orders as a stream | `target/redis/src/t_stream.c#xreadCommand`, `target/redis/src/t_stream.c#xackCommand` | two workers in one group that process and acknowledge orders | every order processed once; XPENDING empty at the end |
| redis-data/stuck-entries | Entries nobody finishes | code | failure | 9 | consumer-groups | Consumer groups and acknowledgements | `target/redis/src/t_stream.c#xautoclaimCommand`, `docs/evidence/streams_pubsub.py` | a recovery loop that claims entries a dead worker left pending | pending list drained; XAUTOCLAIM in the tap; poison entries moved aside after N deliveries |
| redis-data/events | Events that never arrive | code | failure | 9 | pubsub, keyspace-notifications | Orders as a stream | `target/redis/src/pubsub.c#publishCommand`, `target/redis/src/notify.c#notifyKeyspaceEvent` | a fix to a notifier that loses events published while its subscriber reconnects | every event received by the consumer (moved to a stream, or notifications enabled where they fit) |

### Module: redis-data/modules: Documents, search and approximations

- **Assumes:** Objects as hashes
- **Skip if:** you have used JSON, FT.SEARCH, vector sets and Bloom filters in Redis 8

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-data/json-search | Documents, queries and vectors | code | happy | 10 | json, search-query, vector-sets | Objects as hashes | `target/redis-py/redis/commands/json/commands.py#JSONCommands`, `target/redis-py/redis/commands/search/commands.py#SearchCommands`, `target/redis-py/redis/commands/vectorset/commands.py#VectorSetCommands` | gig documents in JSON, an index, a query for jazz gigs with seats left, and "similar gigs" with VSIM | the index exists; the query's results; VSIM in the tap |
| redis-data/approximate | Counting and filtering approximately | code | options | 8 | hyperloglog, bloom | Your first keys | `target/redis/src/hyperloglog.c#pfaddCommand`, `target/redis-py/redis/commands/bf/commands.py#BFCommands` | unique-visitor counts with HyperLogLog and a "seen this code?" Bloom filter | counts within error; MEMORY USAGE far below a set; filter answers |
| redis-data/quiz | Choosing the structure | quiz | judgment | 5 | data-types-choice, streams, pubsub, json | nothing | `target/redis/src/t_stream.c#xaddCommand` | answers | the answers |

### Module: redis-patterns/caching: Caching

- **Assumes:** Keys that expire
- **Skip if:** you have handled stampedes, invalidation races and client-side caching in production

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-patterns/cache-aside | Cache-aside | code | happy | 8 | cache-aside | Keys that expire | `target/redis/src/t_string.c#setGenericCommand` | a cache-aside wrapper around the slow event database | database calls for repeated reads; keys with TTL; correct results |
| redis-patterns/stampede | The stampede at expiry | code | failure | 10 | cache-stampede | Cache-aside | `docs/evidence/client_patterns.py` | a cache that rebuilds each expired key once under 200 concurrent readers | database calls per expired key; no reader errors |
| redis-patterns/invalidation | Stale after update | code | failure | 8 | cache-invalidation | Cache-aside | `target/redis/src/db.c#unlinkCommand` | an update path that invalidates without letting a racing reader put old data back | cache value after a forced race equals the database |
| redis-patterns/client-cache | Client-side caching | code | options | 8 | client-side-caching | Cache-aside | `target/redis-py/redis/cache.py#CacheConfig` | a hot-key reader with redis-py client-side caching | GETs reaching the server; fresh value after another client writes |

### Module: redis-patterns/coordination: Rate limits, locks and idempotency

- **Assumes:** Keys that expire, The counter that lost updates
- **Skip if:** your locks carry owner tokens and fencing, and your writes are idempotent

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-patterns/seat-lock | Holding a seat with a lock | code | happy | 8 | distributed-locks | Keys that expire | `target/redis-py/redis/lock.py#Lock` | a seat hold with SET NX PX and an owner token, released safely | only one buyer holds a seat; release never deletes another owner's lock |
| redis-patterns/rate-limiter | A rate limiter that forgets | code | failure | 9 | rate-limiting | Keys that expire | `target/redis/src/t_string.c#incrbyCommand`, `docs/evidence/client_patterns.py` | a fixed-window limiter that always expires, then a sliding window | no limiter key without TTL even when the process dies between calls; limits enforced |
| redis-patterns/expired-lock | When the lock expires mid-work | experiment | failure | 10 | distributed-locks, fencing-tokens, redlock | Holding a seat with a lock | `target/redis-py/redis/lock.py#Lock`, `docs/evidence/atomicity.py` | fencing tokens checked by the booking store | no double booking when the holder pauses past its TTL |
| redis-patterns/idempotent | Orders that are placed once | code | failure | 9 | idempotency | The counter that lost updates | `target/redis-py/redis/retry.py#Retry` | an order handler keyed by request id | one order per request id when the client retries during a stall |

### Module: redis-patterns/atomicity: Transactions and scripts

- **Assumes:** The counter that lost updates
- **Skip if:** you know MULTI has no rollback, use WATCH loops and keep Lua scripts short and cluster-safe

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-patterns/transactions | MULTI/EXEC has no rollback | code | failure | 8 | multi-exec | The counter that lost updates | `target/redis/src/multi.c#execCommand`, `docs/evidence/atomicity.py` | a checkout that validates before queueing so a failed EXEC never half-applies | stock and sold consistent after a bad order |
| redis-patterns/optimistic | Check-and-set that gives up | code | failure | 8 | watch-cas | MULTI/EXEC has no rollback | `target/redis/src/multi.c#watchCommand` | a WATCH retry loop for seat transfers | every transfer applied once under contention; WatchError retried |
| redis-patterns/lua | Scripts and the script cache | code | failure | 9 | lua-scripts, script-cache, functions | MULTI/EXEC has no rollback | `target/redis/src/eval.c#evalGenericCommand`, `target/redis/src/functions.c#functionLoadCommand` | a take-seats script that survives SCRIPT FLUSH (register_script or a function) | seats correct; calls succeed after the cache is flushed |
| redis-patterns/busy-script | A script that stops the server | code | failure | 7 | long-scripts | Scripts and the script cache | `target/redis/src/script.c#scriptKill`, `target/redis/redis.conf:1603` | a bulk update split into short batches instead of one long script | no BUSY replies to other clients; all records updated |
| redis-patterns/quiz | Picking the right tool | quiz | judgment | 5 | multi-exec, lua-scripts, distributed-locks, cache-aside | nothing | `target/redis-py/redis/lock.py#Lock` | answers | the answers |

### Module: redis-production/memory: Memory and eviction

- **Assumes:** Keys that expire
- **Skip if:** you have picked an eviction policy for a mixed workload and hunted big keys

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-production/sizing | Measuring memory | code | happy | 8 | memory-analysis, encodings | Objects as hashes | `target/redis/src/object.c#memoryCommand`, `target/redis/redis.conf:2006` | a sizing report: bytes per session, total for a million, and a cheaper layout | report values within range of MEMORY USAGE; the cheaper layout's encoding |
| redis-production/eviction | Choosing an eviction policy | config | options | 9 | maxmemory-eviction | Measuring memory | `target/redis/src/evict.c#performEvictions`, `target/redis/redis.conf:1189` | a policy and TTL scheme where cache is evicted and sessions are not | sessions all present after the cache floods memory; evicted_keys > 0 |
| redis-production/full | When memory is full | code | failure | 8 | oom-errors, maxmemory-eviction | Choosing an eviction policy | `target/redis/src/server.c#processCommand`, `docs/evidence/memory.py` | an app that handles OutOfMemoryError and keeps reads working | the app's behaviour when writes are refused; no crash |
| redis-production/big-keys | Big keys | code | failure | 9 | big-keys, unlink-lazyfree, slowlog-latency | Measuring memory | `target/redis/src/lazyfree.c#freeObjAsync`, `target/redis/src/slowlog.c#slowlogPushEntryIfNeeded` | a cleanup that finds the big key from SLOWLOG, reads it in pages and deletes it with UNLINK | no HGETALL/DEL of the big key in the tap; key gone; SLOWLOG clean |

### Module: redis-production/durability: Persistence

- **Assumes:** Your first keys
- **Skip if:** you can say what an RDB-only, AOF everysec and no-persistence Redis lose on a crash

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-production/restart | What survives a restart | experiment | failure | 9 | no-persistence, rdb-snapshots, aof-fsync | Your first keys | `target/redis/redis.conf:454`, `target/redis/redis.conf:1414`, `docs/evidence/memory.py` | persistence settings that keep every acknowledged order through a kill -9 | orders present after the server is killed and restarted |
| redis-production/aof | appendfsync and its price | experiment | options | 8 | aof-fsync | What survives a restart | `target/redis/src/aof.c#flushAppendOnlyFile`, `target/redis/redis.conf:1473` | throughput measured under three fsync policies and a recommendation | measured numbers within range; the chosen setting applied |
| redis-production/durability-quiz | Cache or database? | quiz | judgment | 5 | no-persistence, aof-fsync, rdb-snapshots, topology-choice | nothing | `target/redis/redis.conf:1414` | answers | the answers |

### Module: redis-production/clients: Timeouts, retries, pools and users

- **Assumes:** One client per process
- **Skip if:** you have set timeouts, retry policies and pool sizes on purpose and run one ACL user per service

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-production/timeouts | The retry that doubled a write | experiment | failure | 10 | timeouts-retries, idempotency | One client per process | `target/redis-py/redis/retry.py#Retry`, `target/redis-py/redis/_defaults.py#DEFAULT_RETRY_COUNT`, `docs/evidence/client_patterns.py` | a client configured with deliberate timeouts and a retry policy that never doubles a non-idempotent write | counter equals calls that succeeded during server stalls; reads still retried |
| redis-production/pools | Pools under load | code | failure | 8 | connection-pools, maxclients, connection-reuse | One client per process | `target/redis-py/redis/connection.py#BlockingConnectionPool`, `target/redis/redis.conf:1133` | a worker pool sized against max_connections and maxclients | no MaxConnectionsError or MaxClientsReachedError at 200 concurrent tasks |
| redis-production/acl | A user per application | code | failure | 7 | acl-auth | Your first keys | `target/redis/src/acl.c#aclCommand`, `docs/evidence/extras.py` | an ACL user for the web app limited to its keys and commands | the user can do its job; FLUSHALL and other key families are refused |

### Module: redis-scale/replication: Replicas

- **Assumes:** Your first keys
- **Skip if:** you know replication is asynchronous and what WAIT does and does not promise

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-scale/replicas | Stale reads from a replica | code | failure | 8 | async-replication, read-replicas | Your first keys | `target/redis/src/replication.c#replicaofCommand`, `target/redis/redis.conf:598` | a profile service that reads from replicas but reads its own writes from the primary | read-your-writes holds with a 200 ms replication delay; most reads on the replica |
| redis-scale/wait | WAIT and what it promises | code | options | 8 | wait-command, min-replicas | Stale reads from a replica | `target/redis/src/replication.c#waitCommand`, `target/redis/redis.conf:823` | a payment write that waits for a replica and handles a 0 reply | WAIT in the tap; the program's handling when the replica is cut |

### Module: redis-scale/sentinel: Sentinel

- **Assumes:** Stale reads from a replica
- **Skip if:** your clients connect through Sentinel and you have seen a split brain lose writes

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-scale/sentinel-client | Connecting through Sentinel | code | happy | 8 | sentinel-clients | Stale reads from a replica | `target/redis-py/redis/sentinel.py#Sentinel` | a client that discovers the primary and replicas from Sentinel | commands go to the current primary; reads to a replica |
| redis-scale/failover | Surviving a failover | experiment | failure | 10 | sentinel-failover, sentinel-clients | Connecting through Sentinel | `target/redis/src/sentinel.c#sentinelFailoverSelectSlave`, `target/redis/sentinel.conf:133` | a writer that keeps going through a failover with bounded retries | writes resume on the new primary; errors limited to the failover window |
| redis-scale/split-brain | Split brain | experiment | failure | 10 | split-brain, min-replicas, wait-command, async-replication | Surviving a failover | `target/redis/redis.conf:823`, `docs/evidence/replication.py` | settings and client handling that stop an isolated primary from accepting writes that will be lost | acknowledged writes all present after the partition heals |

### Module: redis-scale/cluster: Redis Cluster

- **Assumes:** One client per process
- **Skip if:** you design keys with hash tags and know what a cluster refuses

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-scale/slots | Keys and slots | code | happy | 8 | hash-slots | One client per process | `target/redis/src/cluster.h#keyHashSlot`, `target/redis-py/redis/cluster.py#RedisCluster` | a RedisCluster client that writes users and reports which shard holds each | keys spread over three shards; the reported slots match CLUSTER KEYSLOT |
| redis-scale/hash-tags | Keeping keys together | code | failure | 9 | hash-tags, crossslot, hash-slots | Keys and slots | `target/redis/src/cluster.c#getNodeByQuery`, `docs/evidence/cluster.py` | a key scheme with hash tags so a cart transaction works in the cluster, without one hot shard | no CROSSSLOT in the tap; cart keys share a slot; keys still spread |
| redis-scale/cluster-scripts | Pipelines and scripts in a cluster | code | failure | 8 | cluster-pipelines, crossslot, lua-scripts | Keeping keys together | `target/redis-py/redis/cluster.py#ClusterPipeline` | a batch job and a script that work in the cluster | the job's results; script keys in one slot; pipeline split per node |
| redis-scale/redirects | Redirects during a migration | experiment | failure | 8 | moved-ask | Keys and slots | `target/redis/src/cluster.c#clusterRedirectClient`, `target/redis-py/redis/cluster.py#NodesManager` | a reader that keeps working while a slot migrates, and an explanation of the redirects | no errors during the migration; ASK and MOVED counts from the tap |
| redis-scale/shard-down | When a shard goes down | experiment | failure | 9 | cluster-failover, full-coverage | Keys and slots | `target/redis/redis.conf:1741`, `target/redis/redis.conf:1625` | a service that degrades for one shard's keys and recovers after promotion | errors limited to the dead shard's slots; writes resume |
| redis-scale/quiz | Replicas, Sentinel or Cluster? | quiz | judgment | 5 | topology-choice, hash-slots, sentinel-failover | nothing | `target/redis/redis.conf:1611` | answers | the answers |

### Module: redis-multisite/sites: Two sites

- **Assumes:** Stale reads from a replica, Holding a seat with a lock
- **Skip if:** you have designed a cross-region Redis and know what each site loses

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-multisite/two-sites | Two sites, one primary | code | happy | 7 | cross-site-replica | Stale reads from a replica | `target/redis/src/replication.c#replicaofCommand` | a service in site B that reads locally and writes to site A | writes on site A only; reads on site B; replication lag measured |
| redis-multisite/lose-a-region | Losing a region | experiment | failure | 9 | cross-site-replica, topology-choice | Two sites, one primary | `docs/evidence/multisite.py` | a promotion runbook in code and a measure of what was lost | the program's count of lost payments matches the store; site B promoted |
| redis-multisite/client-failover | Failing over from the client | code | failure | 10 | client-failover | Losing a region | `target/redis-py/redis/multidb/client.py#MultiDBClient`, `docs/evidence/extras.py` | a MultiDBClient setup that fails over and a promotion step so writes resume | writes resume on site B after site A dies; no ReadOnlyError after promotion |
| redis-multisite/active-locks | Locks when both sites accept writes | experiment | failure | 10 | active-active, distributed-locks | Holding a seat with a lock | `docs/evidence/multisite.py` | a seat-hold design that stays correct with two active sites (home-site ownership) | no seat held by two clients in the simulated active-active sites |
| redis-multisite/counters | Counters across sites | experiment | failure | 8 | crdt-counters | Locks when both sites accept writes | `docs/evidence/multisite.py` | a counter design that survives last-writer-wins replication | final totals equal the sum of increments in both sites |
| redis-multisite/redlock | Redlock and its critics | quiz | judgment | 7 | redlock, fencing-tokens | When the lock expires mid-work | `target/redis-py/redis/lock.py#Lock` | answers | the answers |
| redis-multisite/topology | Choosing a topology | quiz | judgment | 8 | topology-choice, active-active, cross-site-replica | nothing | `target/redis/sentinel.conf:92` | answers to four design briefs | the answers |

### Module: redis-incidents/gigtix: Incidents on gigtix

- **Assumes:** the track lessons each incident draws on (listed in each lesson)
- **Skip if:** never; this is the capstone

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| redis-incidents/logged-out | Logged out every evening | incident | capstone | 12 | maxmemory-eviction, memory-analysis | Choosing an eviction policy | `target/redis/src/evict.c#performEvictions` | when / where / what / evidence | answers against the injected fault; the evidence command run against gigtix's Redis |
| redis-incidents/stampede | The page that times out every few minutes | incident | capstone | 12 | cache-stampede, ttl-expiry | The stampede at expiry | `docs/evidence/client_patterns.py` | when / where / what / evidence | answers; evidence |
| redis-incidents/double-booked | Two people, one seat | incident | capstone | 12 | distributed-locks, fencing-tokens | When the lock expires mid-work | `target/redis-py/redis/lock.py#Lock` | when / where / what / evidence | answers; evidence |
| redis-incidents/stuck-orders | Confirmations that never arrive | incident | capstone | 12 | consumer-groups | Entries nobody finishes | `target/redis/src/t_stream.c#xpendingCommand` | when / where / what / evidence | answers; evidence |
| redis-incidents/latency-spikes | Everything freezes for a moment | incident | capstone | 12 | big-keys, keys-vs-scan, slowlog-latency | Big keys | `target/redis/src/slowlog.c#slowlogPushEntryIfNeeded` | when / where / what / evidence | answers; evidence |
| redis-incidents/lost-bookings | Bookings gone after the failover | incident | capstone | 14 | split-brain, async-replication, topology-choice | Split brain | `target/redis/src/sentinel.c#sentinelFailoverSelectSlave` | when / where / what / evidence | answers; evidence |
| redis-incidents/double-charged | Charged twice during a blip | incident | capstone | 12 | timeouts-retries, idempotency | The retry that doubled a write | `target/redis-py/redis/retry.py#Retry` | when / where / what / evidence | answers; evidence |

## Capstone incidents

The scenario is **gigtix**, a small ticketing site on its own Redis (a primary, a replica and
three Sentinels): `web` (event pages cached with cache-aside, sessions), `holds` (seat
holds with locks), `checkout` (orders appended to a stream; payments through a simulated
provider), `mailer` (a consumer group that sends confirmations), `trending` (a sorted-set
leaderboard), `reports` (an admin job) and a deliberately slow `eventdb`. Every service
exports Prometheus metrics; VictoriaMetrics scrapes them and gigtix's Redis INFO.

| id | Symptom brief | Hidden fault | Fault | Misleading symptom | Signals | When / where / what | Evidence |
|---|---|---|---|---|---|---|---|
| redis-incidents/logged-out | "Customers say they get logged out, usually when traffic picks up. Support also mentions a login deploy, a new CDN rule and the trending widget going live." | The cache was moved into the session Redis with `allkeys-lru`; when cached pages fill memory, sessions are evicted | `eviction-allkeys` | login errors in `web` look like an auth bug | `metric:redis_evicted_keys_total`, `metric:gigtix_web_session_misses_total`, `metric:redis_memory_used_bytes` | when evictions start / gigtix Redis policy, not web / cache and sessions share an allkeys policy | `CONFIG GET maxmemory-policy`; `INFO stats` evicted_keys |
| redis-incidents/stampede | "Event pages hang for a few seconds every five minutes, then they're fine. The database team says it's being hammered." | Every cached event page is written with the same TTL at warm-up; they expire together and every request rebuilds from the database | `ttl-sync` | eventdb CPU and latency look like a database problem | `metric:gigtix_eventdb_queries_total`, `metric:gigtix_web_cache_misses_total`, `metric:redis_expired_keys_total` | when misses spike / web's cache TTLs / synchronised expiry with no rebuild lock | `TTL` on several `page:` keys shows identical values |
| redis-incidents/double-booked | "Two customers were sold the same seat on Friday. Payments were slow that evening." | Seat-hold lock TTL is shorter than checkout takes when payments slow down; a second buyer acquires the expired lock | `payment-slow` | the payment provider's latency looks like the cause | `metric:gigtix_checkout_duration_seconds`, `metric:gigtix_holds_lock_lost_total`, `metric:gigtix_orders_total` | when checkout p99 passes the lock TTL / holds' lock TTL / lock expires while held, no fencing | `PTTL lock:seat:*` vs checkout duration; orders with the same seat |
| redis-incidents/stuck-orders | "Some customers never get a confirmation email. Orders show as paid. The mail provider says they never got the requests." | A mailer worker crashed holding entries; the group only reads new entries, so its pending entries are never claimed | `mailer-crash` | the mail provider is blamed | `metric:gigtix_mailer_sent_total`, `metric:redis_stream_pending` | when the worker died / mailer consumer group / PEL entries never claimed | `XPENDING orders mailer` shows idle entries for a dead consumer |
| redis-incidents/latency-spikes | "Every few minutes everything on the site freezes for a moment, all pages at once. Network team sees nothing." | The admin report job runs KEYS and HGETALL on a huge hash; the server is single-threaded for commands | `report-job` | every service's latency spikes, so the network is blamed | `metric:gigtix_redis_command_duration_seconds`, `metric:redis_slowlog_length` | when the job starts / reports / O(n) commands on a big keyspace and big key | `SLOWLOG GET 10` |
| redis-incidents/lost-bookings | "After last night's Redis failover some bookings disappeared, but customers have confirmation pages. There were also two app deploys yesterday." | The primary was partitioned from the Sentinels and replica but not from the app; it kept acknowledging writes that were discarded when it rejoined as a replica | `primary-partition` | the deploys look like a bug that lost data | `metric:redis_connected_slaves`, `metric:gigtix_bookings_total`, Sentinel events | when the partition started / the old primary / split brain with no min-replicas | `INFO replication` role history; Sentinel `+switch-master` event; bookings count gap |
| redis-incidents/double-charged | "A few customers were charged twice for one order during a short Redis blip this morning." | Redis stalled briefly; redis-py's default retry resent the payment-capture command after a timeout although Redis had executed it | `redis-stall` | the payment provider is blamed for duplicate captures | `metric:gigtix_checkout_redis_retries_total`, `metric:gigtix_payments_captured_total` | when the stall happened / checkout's Redis client / non-idempotent write retried on timeout | duplicate `capture` entries for one order id in the payments stream |

## Decisions

- **Real Redis, not a simulator.** Every run gets its own `redis-server` processes (and `redis-sentinel` where needed), started by the redislab service in milliseconds to two seconds (`docs/environment.md`). The command tap gives checks the request-level view the S3 course has.
- **Python and redis-py 8.2 for every code lesson.** Learners write `redis.Redis.from_url(os.environ["REDIS_URL"])` (or the Sentinel, cluster and multi-site variants with the environment variables the lab sets), so the code works unchanged elsewhere.
- **Multisite is taught on open-source Redis.** A real cross-site replica over a delayed link; active-active is a lab simulation (a sync agent that replicates writes between two independent servers with last-writer-wins and an optional counter merge). Lessons say plainly that it is a simulation and what Redis Enterprise's CRDT-based Active-Active does differently, without claiming measured behaviour of a product the lab does not run.
- **Experiments inject faults while the learner's program runs**: link delay, a server stall (`DEBUG SLEEP`), kills, partitions (dropping a node's internal links only), slot migration and WAN cuts. Fault timing is randomised within a range so programs cannot sleep past it.
- **Operator tasks are out of scope** (installation, resharding by hand, defragmentation, TLS certificates); developers see their effects in lessons where it matters.
- **Incidents use VictoriaMetrics**, already part of the Benchtop stack, scraping gigtix and its Redis.
