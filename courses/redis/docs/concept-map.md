# Concept map: Redis for the developers and architects who build on it

## Subject

- **Target:** open-source Redis 8.2.13 (`target/redis/src/version.h`), the `redis:8.2` image
  with its bundled modules (JSON, Search, Bloom, TimeSeries; vector sets built in), used from
  Python through redis-py 8.2.0 (`target/redis-py/redis/__init__.py`). The course runs real
  `redis-server` and `redis-sentinel` processes per learner run: standalone, primary plus
  replicas, Sentinel, a 3-shard cluster, and two "sites". Multisite is taught on open-source
  Redis: a real cross-site replica, plus a lab simulation of active-active replication (last
  writer wins, counters merged or not) so learners can see what happens to locks and counters
  when two sites accept writes. Redis Enterprise's Active-Active is described, not run.
- **Audience:** application developers and architects. They know Python, have used a
  database and an HTTP API, and may have used Redis as a cache with GET and SET. They design
  and write the code that talks to Redis and choose topologies; they do not install, patch or
  operate Redis servers.
- **Evidence used:** scripts run against the lab at the pinned versions, with their output
  (`docs/evidence/*.py`, `*.out`); the Redis source and its annotated configuration files
  (`target/redis/redis.conf`, `target/redis/sentinel.conf`); redis-py's source, its default
  retry and pool settings and its exception classes. Confusion scores of 4 and 5 cite an
  evidence output that shows the behaviour people get wrong, or a warning in `redis.conf`.
- **Research sources used:** redis.io documentation and the redis-py documentation (for
  version differences and to find candidate failure modes, never to confirm them); the
  Redis release notes for 8.0–8.2 (`target/redis/00-RELEASENOTES`).

## Inventory

| Component | Kind | Artifacts |
|---|---|---|
| Server: command dispatch | service | `target/redis/src/server.c#processCommand`, `target/redis/src/server.c#infoCommand` |
| Strings, keys, expiry | service | `target/redis/src/t_string.c#setGenericCommand`, `target/redis/src/expire.c#expireGenericCommand`, `target/redis/src/db.c#scanGenericCommand` |
| Data types | service | `target/redis/src/t_hash.c#hsetCommand`, `target/redis/src/t_list.c#lmoveCommand`, `target/redis/src/t_zset.c#zaddCommand`, `target/redis/src/t_stream.c#xaddCommand` |
| Transactions and scripting | service | `target/redis/src/multi.c#execCommand`, `target/redis/src/eval.c#evalGenericCommand`, `target/redis/src/functions.c#functionLoadCommand` |
| Memory and eviction | service | `target/redis/src/evict.c#performEvictions`, `target/redis/redis.conf:1189` |
| Persistence | service | `target/redis/src/aof.c#flushAppendOnlyFile`, `target/redis/src/rdb.c#bgsaveCommand` |
| Replication | service | `target/redis/src/replication.c#waitCommand`, `target/redis/src/replication.c#replicaofCommand` |
| Sentinel | service | `target/redis/src/sentinel.c#sentinelFailoverSelectSlave`, `target/redis/sentinel.conf:92` |
| Cluster | service | `target/redis/src/cluster.c#getNodeByQuery`, `target/redis/src/cluster.h#keyHashSlot` |
| Pub/sub and notifications | service | `target/redis/src/pubsub.c#publishCommand`, `target/redis/src/notify.c#notifyKeyspaceEvent` |
| Modules: JSON, Search, Bloom, vector sets | service | `target/redis-py/redis/commands/json/commands.py#JSONCommands`, `target/redis-py/redis/commands/search/commands.py#SearchCommands`, `target/redis-py/redis/commands/bf/commands.py#BFCommands`, `target/redis-py/redis/commands/vectorset/commands.py#VectorSetCommands` |
| Configuration | config | `target/redis/redis.conf`, `target/redis/sentinel.conf` |
| redis-py client | library | `target/redis-py/redis/client.py#Redis`, `target/redis-py/redis/connection.py#ConnectionPool`, `target/redis-py/redis/retry.py#Retry` |
| redis-py cluster, Sentinel, multi-site | library | `target/redis-py/redis/cluster.py#RedisCluster`, `target/redis-py/redis/sentinel.py#Sentinel`, `target/redis-py/redis/multidb/client.py#MultiDBClient` |
| Introspection | CLI / commands | `target/redis/src/slowlog.c#slowlogPushEntryIfNeeded`, `target/redis/src/latency.c#latencyCommand`, `target/redis/src/object.c#memoryCommand` |

## Concepts

Scores are 1–5. Priority = frequency + blast + confusion.

| id | Concept | Freq | Blast | Confusion | Priority | Artifacts | Confusion evidence |
|---|---|---|---|---|---|---|---|
| keys-strings | Keys and string values: GET, SET, SET NX/XX, GETEX, INCR, the keyspace as one flat namespace | 5 | 2 | 2 | 9 | `target/redis/src/t_string.c#setGenericCommand`, `target/redis/src/t_string.c#getexCommand` | Missing key returns None, not an error (`docs/evidence/basics.out`) |
| ttl-expiry | TTLs: EX/PX, EXPIRE, TTL −1/−2, a plain SET clearing the TTL, KEEPTTL, lazy and active expiry | 5 | 4 | 4 | 13 | `target/redis/src/expire.c#expireGenericCommand`, `target/redis/src/expire.c#activeExpireCycle`, `target/redis/src/t_string.c#setGenericCommand` | Plain SET on a key with a TTL leaves it at −1, forever (`docs/evidence/basics.out`) |
| key-naming | Key naming: `object:id:field`, prefixes for ACLs and SCAN, key size | 4 | 2 | 2 | 8 | `target/redis/src/db.c#scanGenericCommand` | none local |
| data-types-choice | Choosing a type: string vs hash vs JSON vs list vs set vs sorted set vs stream for a given access pattern | 4 | 3 | 3 | 10 | `target/redis/src/db.c#typeCommand`, `target/redis/src/t_hash.c#hsetCommand` | WRONGTYPE when two code paths disagree on a key's type (`docs/evidence/basics.out`) |
| wrongtype | WRONGTYPE and "not an integer" errors: Redis types are per key and checked per command | 3 | 2 | 2 | 7 | `target/redis/src/t_string.c#incrbyCommand` | `INCR` on "9.99" fails (`docs/evidence/basics.out`) |
| decode-responses | Bytes vs str in redis-py: `decode_responses`, encodings, binary values | 4 | 2 | 3 | 9 | `target/redis-py/redis/client.py#Redis` | Default returns bytes (`docs/evidence/basics.out`) |
| keys-vs-scan | KEYS blocks the server; SCAN is a cursor that may return nothing per call; `scan_iter` | 3 | 5 | 4 | 12 | `target/redis/src/db.c#keysCommand`, `target/redis/src/db.c#scanGenericCommand` | One SCAN call returned 0 of 11 matches; KEYS 175 ms on 1M keys (`docs/evidence/basics.out`) |
| pipelining-rtt | Round trips dominate latency; pipelines batch commands without atomicity | 4 | 3 | 3 | 10 | `target/redis-py/redis/client.py#Pipeline` | 200 SETs 0.586 s vs 0.007 s pipelined at 2 ms RTT (`docs/evidence/basics.out`) |
| atomic-commands | Read-modify-write races; single commands (INCR, HINCRBY, SET NX, LMOVE) are atomic | 4 | 4 | 4 | 12 | `target/redis/src/t_string.c#incrbyCommand` | 4 threads of GET+SET ended at 677 of 2000 (`docs/evidence/basics.out`) |
| connection-reuse | One client per process, shared; not a new client per request | 4 | 4 | 3 | 11 | `target/redis-py/redis/connection.py#ConnectionPool` | 50 requests opened 50 connections (`docs/evidence/basics.out`) |
| hashes | Hashes as objects: HSET, HGETALL, HINCRBY, partial updates | 4 | 2 | 2 | 8 | `target/redis/src/t_hash.c#hsetCommand`, `target/redis/src/t_hash.c#hgetallCommand` | none local |
| hash-field-ttl | Per-field expiry on hashes (HEXPIRE, HGETEX), new in Redis 7.4/8 | 2 | 2 | 3 | 7 | `target/redis/src/t_hash.c#hexpireGenericCommand` | Field disappears while the key stays (`docs/evidence/client_patterns.out`) |
| lists-queues | Lists as queues: LPUSH/BRPOP, reliable queues with LMOVE and a processing list | 3 | 3 | 2 | 8 | `target/redis/src/t_list.c#lmoveCommand`, `target/redis/src/t_list.c#blpopCommand` | none local |
| sets | Sets: membership, SINTER, SRANDMEMBER, uniqueness | 3 | 1 | 1 | 5 | `target/redis/src/t_set.c#saddCommand` | none local |
| sorted-sets | Sorted sets: leaderboards, ranges by score, time-ordered indexes, ZADD flags | 3 | 2 | 2 | 7 | `target/redis/src/t_zset.c#zaddCommand` | none local |
| hyperloglog | HyperLogLog: approximate distinct counts in 12 KB | 2 | 2 | 3 | 7 | `target/redis/src/hyperloglog.c#pfaddCommand` | PFCOUNT of 100000 returns 100420 (`docs/evidence/client_patterns.out`) |
| niche-types | Bitmaps, geospatial indexes and TimeSeries: special-purpose types most applications never need | 1 | 1 | 2 | 4 | `target/redis/src/bitops.c#setbitCommand`, `target/redis/src/geo.c#geosearchCommand`, `target/redis-py/redis/commands/timeseries/commands.py#TimeSeriesCommands` | none local |
| json | JSON documents: JSON.SET/GET, paths, NUMINCRBY, vs hashes | 3 | 2 | 2 | 7 | `target/redis-py/redis/commands/json/commands.py#JSONCommands` | `$` paths return arrays (`docs/evidence/client_patterns.out`) |
| search-query | Secondary indexes and queries: FT.CREATE, FT.SEARCH over hashes and JSON | 2 | 2 | 3 | 7 | `target/redis-py/redis/commands/search/commands.py#SearchCommands` | Tag and numeric query syntax (`docs/evidence/client_patterns.out`) |
| vector-sets | Vector similarity: vector sets (VADD/VSIM) and vector fields in Search | 2 | 1 | 3 | 6 | `target/redis-py/redis/commands/vectorset/commands.py#VectorSetCommands` | none local |
| bloom | Probabilistic filters: Bloom and Cuckoo, false positives by design | 2 | 2 | 3 | 7 | `target/redis-py/redis/commands/bf/commands.py#BFCommands` | 4 false positives in 2000 at 1 % (`docs/evidence/client_patterns.out`) |
| streams | Streams: XADD with IDs, XRANGE, XREAD, trimming with MAXLEN/MINID | 3 | 2 | 3 | 8 | `target/redis/src/t_stream.c#xaddCommand`, `target/redis/src/t_stream.c#xtrimCommand` | `~` trimming is approximate (`docs/evidence/streams_pubsub.out`) |
| consumer-groups | Consumer groups: XREADGROUP, the pending entries list, XACK, XAUTOCLAIM, delivery counts | 3 | 4 | 4 | 11 | `target/redis/src/t_stream.c#xreadCommand`, `target/redis/src/t_stream.c#xautoclaimCommand`, `target/redis/src/t_stream.c#xpendingCommand` | A dead worker's 5 entries stay pending; `>` never redelivers them (`docs/evidence/streams_pubsub.out`) |
| pubsub | Pub/sub: fire and forget, no storage, slow subscribers disconnected; sharded pub/sub in a cluster | 3 | 3 | 4 | 10 | `target/redis/src/pubsub.c#publishCommand`, `target/redis/src/pubsub.c#spublishCommand`, `target/redis/redis.conf:2147` | PUBLISH returns 0 with no subscribers; slow subscriber cut off (`docs/evidence/streams_pubsub.out`) |
| keyspace-notifications | Keyspace notifications: off by default, at-most-once, expired events late | 2 | 3 | 4 | 9 | `target/redis/src/notify.c#notifyKeyspaceEvent`, `target/redis/redis.conf:1999` | Default `notify-keyspace-events ""` (`docs/evidence/streams_pubsub.out`) |
| cache-aside | Cache-aside: read through, populate with a TTL, what to cache and for how long | 5 | 3 | 2 | 10 | `target/redis/src/t_string.c#setGenericCommand` | none local |
| cache-stampede | Stampedes on expiry: many misses rebuild the same key; locks, early refresh, jitter | 3 | 4 | 4 | 11 | `target/redis/src/expire.c#activeExpireCycle` | 1000 reads of 50 expired keys made 686 database calls (`docs/evidence/client_patterns.out`) |
| cache-invalidation | Invalidation: delete on write, races between write and refill, versioned keys | 4 | 3 | 3 | 10 | `target/redis/src/db.c#unlinkCommand` | Stale reads after a refill race (`docs/evidence/replication.out`) |
| client-side-caching | Client-side caching: CLIENT TRACKING, redis-py `CacheConfig`, invalidation messages | 2 | 2 | 4 | 8 | `target/redis-py/redis/cache.py#CacheConfig`, `target/redis/src/tracking.c#enableTracking` | 100 GETs reached the server once (`docs/evidence/client_patterns.out`) |
| rate-limiting | Rate limiters: fixed window with INCR+EXPIRE, sliding window with sorted sets, token bucket in Lua | 3 | 3 | 3 | 9 | `target/redis/src/t_string.c#incrbyCommand`, `target/redis/src/expire.c#expireGenericCommand` | Limiter key with no TTL blocks the user forever (`docs/evidence/client_patterns.out`) |
| distributed-locks | Locks: SET NX PX, owner tokens, safe release, expiry while still working | 3 | 5 | 5 | 13 | `target/redis-py/redis/lock.py#Lock`, `target/redis/src/t_string.c#setGenericCommand` | A lock expired mid-work; a naive DEL removed another holder's lock (`docs/evidence/atomicity.out`) |
| fencing-tokens | Fencing tokens: making a lock safe by having the resource reject stale holders | 2 | 5 | 4 | 11 | `target/redis/src/t_string.c#incrbyCommand` | Two holders at once after expiry (`docs/evidence/atomicity.out`) |
| idempotency | Idempotency keys and retried writes: SET NX with a request id, at-least-once effects | 3 | 4 | 3 | 10 | `target/redis-py/redis/retry.py#Retry` | One INCR call applied twice by the client's retry (`docs/evidence/client_patterns.out`) |
| multi-exec | MULTI/EXEC: queued, isolated, but no rollback on runtime errors | 3 | 4 | 5 | 12 | `target/redis/src/multi.c#execCommand` | DECR applied though another command in the same EXEC failed (`docs/evidence/atomicity.out`) |
| watch-cas | WATCH for optimistic concurrency, `WatchError` and retry loops | 3 | 3 | 3 | 9 | `target/redis/src/multi.c#watchCommand`, `target/redis-py/redis/client.py#Pipeline` | EXEC aborted after another client wrote (`docs/evidence/atomicity.out`) |
| lua-scripts | Lua scripts: EVAL, KEYS vs ARGV, atomic multi-step logic | 3 | 3 | 3 | 9 | `target/redis/src/eval.c#evalGenericCommand`, `target/redis-py/redis/commands/core.py#Script` | none local |
| script-cache | The script cache: EVALSHA, NOSCRIPT after a flush or failover, `register_script` | 2 | 3 | 3 | 8 | `target/redis/src/eval.c#evalGenericCommand` | NoScriptError after SCRIPT FLUSH (`docs/evidence/atomicity.out`) |
| long-scripts | Long scripts block every client: BUSY, `busy-reply-threshold`, SCRIPT KILL | 2 | 5 | 3 | 10 | `target/redis/src/script.c#scriptKill`, `target/redis/redis.conf:1603` | BUSY to other clients after 1 s (`docs/evidence/atomicity.out`) |
| functions | Functions: FUNCTION LOAD, FCALL, libraries that persist and replicate | 2 | 2 | 2 | 6 | `target/redis/src/functions.c#functionLoadCommand` | Survive SCRIPT FLUSH (`docs/evidence/atomicity.out`) |
| maxmemory-eviction | maxmemory and eviction policies: noeviction, allkeys-lru/lfu, volatile-*, mixing cache and data | 4 | 5 | 4 | 13 | `target/redis/src/evict.c#performEvictions`, `target/redis/src/evict.c#evictionPoolPopulate`, `target/redis/redis.conf:1189` | allkeys-lru evicted all 200 sessions (`docs/evidence/memory.out`) |
| oom-errors | OOM errors: writes refused at maxmemory, reads and deletes still served | 3 | 4 | 3 | 10 | `target/redis/src/server.c#processCommand`, `target/redis/redis.conf:1160` | volatile-lru with no TTL keys refuses writes (`docs/evidence/memory.out`) |
| encodings | Compact encodings: listpack vs hashtable, thresholds, memory per key | 2 | 2 | 3 | 7 | `target/redis/src/object.c#objectCommand`, `target/redis/redis.conf:2006` | 513 fields: 5152 → 28800 bytes (`docs/evidence/memory.out`) |
| big-keys | Big keys: million-field hashes, O(n) commands, latency spikes, uneven shards | 3 | 4 | 3 | 10 | `target/redis/src/t_hash.c#hgetallCommand`, `target/redis/src/object.c#memoryCommand` | DEL of a 1M-field hash 182 ms (`docs/evidence/memory.out`) |
| unlink-lazyfree | UNLINK and lazy freeing vs DEL | 2 | 3 | 3 | 8 | `target/redis/src/db.c#unlinkCommand`, `target/redis/src/lazyfree.c#freeObjAsync`, `target/redis/redis.conf:1302` | `lazyfree-lazy-user-del no` by default (`docs/evidence/memory.out`) |
| memory-analysis | Measuring memory: MEMORY USAGE, INFO memory, sizing a dataset | 3 | 2 | 2 | 7 | `target/redis/src/object.c#memoryCommand` | none local |
| no-persistence | Redis as a cache vs a database: no persistence means a restart is an empty server | 3 | 5 | 4 | 12 | `target/redis/redis.conf:454`, `target/redis/redis.conf:1414` | kill -9 left 0 of 1000 keys (`docs/evidence/memory.out`) |
| aof-fsync | AOF and `appendfsync`: what everysec and always really protect against; WAITAOF | 2 | 4 | 4 | 10 | `target/redis/src/aof.c#flushAppendOnlyFile`, `target/redis/redis.conf:1473` | everysec kept all 1000 keys after a process crash (`docs/evidence/memory.out`) |
| rdb-snapshots | RDB snapshots: point-in-time, the writes since the last save are lost | 2 | 4 | 3 | 9 | `target/redis/src/rdb.c#bgsaveCommand` | 500 writes after SAVE lost (`docs/evidence/memory.out`) |
| timeouts-retries | Client timeouts and retries: socket_timeout, redis-py's default Retry(10), retried non-idempotent writes | 4 | 5 | 5 | 14 | `target/redis-py/redis/retry.py#Retry`, `target/redis-py/redis/backoff.py#ExponentialWithJitterBackoff`, `target/redis-py/redis/_defaults.py#DEFAULT_RETRY_COUNT` | One INCR call that returned success incremented twice (`docs/evidence/client_patterns.out`); `Redis()` retries 10 times but `Redis.from_url()` not at all (`docs/evidence/engine_spike.out`, `target/redis-py/redis/connection.py:1164`) |
| connection-pools | Connection pools: max_connections, BlockingConnectionPool, pool per process | 4 | 4 | 3 | 11 | `target/redis-py/redis/connection.py#ConnectionPool`, `target/redis-py/redis/connection.py#BlockingConnectionPool` | MaxConnectionsError at 100 by default (`docs/evidence/client_patterns.out`) |
| maxclients | Server connection limit: maxclients, idle timeouts | 2 | 4 | 2 | 8 | `target/redis/redis.conf:1133`, `target/redis/redis.conf:160` | none local |
| async-client | redis.asyncio: the same client for asyncio services | 3 | 2 | 2 | 7 | `target/redis-py/redis/asyncio/client.py#Redis` | none local |
| resp3 | RESP2 vs RESP3: protocol, push messages, response shapes | 1 | 1 | 2 | 4 | `target/redis/src/networking.c#helloCommand` | none local |
| acl-auth | Authentication and ACL users per application: key patterns, command categories | 3 | 4 | 2 | 9 | `target/redis/src/acl.c#aclCommand`, `target/redis/src/acl.c#ACLCheckAllPerm` | none local |
| slowlog-latency | Finding slow commands: SLOWLOG, LATENCY, INFO commandstats | 3 | 3 | 2 | 8 | `target/redis/src/slowlog.c#slowlogPushEntryIfNeeded`, `target/redis/src/latency.c#latencyCommand`, `target/redis/redis.conf:1905` | none local |
| async-replication | Replication is asynchronous: a primary acknowledges before replicas have the write | 3 | 5 | 4 | 12 | `target/redis/src/replication.c#replicaofCommand` | Replica read right after a write returned None (`docs/evidence/replication.out`) |
| read-replicas | Reading from replicas: stale reads, read-your-writes, read-only replicas | 3 | 3 | 3 | 9 | `target/redis/redis.conf:598`, `target/redis-py/redis/sentinel.py#Sentinel` | ReadOnlyError when writing to a replica (`docs/evidence/replication.out`) |
| wait-command | WAIT: how many replicas have a write, and what it does not guarantee | 2 | 4 | 4 | 10 | `target/redis/src/replication.c#waitCommand` | WAIT returned 0 with the replica cut and the write stayed (`docs/evidence/replication.out`) |
| min-replicas | min-replicas-to-write: refusing writes when replicas are gone | 1 | 4 | 3 | 8 | `target/redis/redis.conf:823` | NOREPLICAS (`docs/evidence/replication.out`) |
| sentinel-failover | Sentinel: quorum, down-after, automatic promotion, the write gap during failover | 3 | 5 | 3 | 11 | `target/redis/src/sentinel.c#sentinelFailoverSelectSlave`, `target/redis/src/sentinel.c#sentinelCheckSubjectivelyDown`, `target/redis/sentinel.conf:133` | Writes failed for 2.7 s (`docs/evidence/replication.out`) |
| sentinel-clients | Sentinel-aware clients: `master_for`, `slave_for`, discovery, reconnect | 3 | 4 | 3 | 10 | `target/redis-py/redis/sentinel.py#Sentinel`, `target/redis-py/redis/sentinel.py#SentinelConnectionPool` | MasterNotFoundError during failover (`docs/evidence/replication.out`) |
| split-brain | Split brain: an isolated primary keeps accepting writes that are discarded on healing | 2 | 5 | 5 | 12 | `target/redis/src/sentinel.c#sentinelFailoverSelectSlave`, `target/redis/redis.conf:823` | 53 acknowledged writes lost after healing (`docs/evidence/replication.out`) |
| hash-slots | Cluster hash slots: CRC16 of the key into 16384 slots spread over shards | 3 | 4 | 3 | 10 | `target/redis/src/cluster.h#keyHashSlot`, `target/redis/src/cluster.c#getNodeByQuery` | KEYSLOT user:1 / user:2 land on different shards (`docs/evidence/cluster.out`) |
| hash-tags | Hash tags: `{user:1}:cart` to co-locate keys, and hot shards from bad tags | 3 | 4 | 4 | 11 | `target/redis/src/cluster.h#keyHashSlot` | `{}x` is not a tag (`docs/evidence/cluster.out`) |
| crossslot | CROSSSLOT: multi-key commands, transactions and scripts across slots | 3 | 4 | 4 | 11 | `target/redis/src/cluster.c#getNodeByQuery`, `target/redis-py/redis/exceptions.py#ClusterCrossSlotError` | MSET, EVAL and transactions refused across slots (`docs/evidence/cluster.out`) |
| moved-ask | MOVED and ASK redirects, slot migration, the client's slot map | 2 | 3 | 4 | 9 | `target/redis/src/cluster.c#clusterRedirectClient`, `target/redis-py/redis/cluster.py#NodesManager` | ASK then ASKING mid-migration (`docs/evidence/cluster.out`) |
| cluster-pipelines | Pipelines in a cluster: split per node, not atomic, not ordered across nodes | 2 | 3 | 3 | 8 | `target/redis-py/redis/cluster.py#ClusterPipeline` | One pipeline touched all 3 nodes (`docs/evidence/cluster.out`) |
| cluster-failover | Cluster availability: a primary failing, node timeout, writes to its slots failing | 2 | 5 | 3 | 10 | `target/redis/redis.conf:1625`, `target/redis-py/redis/cluster.py#RedisCluster` | 4.0 s of failed writes for one shard (`docs/evidence/cluster.out`) |
| full-coverage | `cluster-require-full-coverage`: whole cluster down vs partial availability | 1 | 4 | 3 | 8 | `target/redis/redis.conf:1741` | 67 ok / 33 failed with one shard gone (`docs/evidence/cluster.out`) |
| topology-choice | Choosing a topology: standalone, replicas + Sentinel, cluster, multi-site; what each costs and loses | 2 | 5 | 4 | 11 | `target/redis/redis.conf:1611`, `target/redis/sentinel.conf:92` | Each topology loses different writes on failure (`docs/evidence/replication.out`, `docs/evidence/cluster.out`, `docs/evidence/multisite.out`) |
| cross-site-replica | Cross-site replication on OSS: a replica in another region, WAN lag, promotion loses the tail | 1 | 5 | 4 | 10 | `target/redis/src/replication.c#replicaofCommand` | 1 of 200 acknowledged payments survived promotion (`docs/evidence/multisite.out`) |
| active-active | Active-active writes in two sites: conflicts, last writer wins, locks that both sites grant | 1 | 5 | 5 | 11 | `docs/evidence/multisite.py` | Both sites granted the same lock (`docs/evidence/multisite.out`) |
| crdt-counters | Conflict-free counters: merging deltas vs overwriting values | 1 | 4 | 4 | 9 | `docs/evidence/multisite.py` | 300+300 INCR ended at 600 merged, 300 with LWW (`docs/evidence/multisite.out`) |
| client-failover | Client-side failover between sites: redis-py `MultiDBClient`, health checks, circuit breakers | 1 | 4 | 4 | 9 | `target/redis-py/redis/multidb/client.py#MultiDBClient`, `target/redis-py/redis/multidb/config.py#MultiDbConfig` | Client switched to a replica site and got ReadOnlyError until someone promoted it (`docs/evidence/extras.out`) |
| redlock | Redlock across independent primaries and why it is debated | 1 | 4 | 5 | 10 | `target/redis-py/redis/lock.py#Lock` | Lock validity depends on timing; a pause past the TTL breaks it (`docs/evidence/atomicity.out`) |
| io-threads | Threaded I/O on the server | 1 | 2 | 2 | 5 | `target/redis/redis.conf:1334` | none local |
| defrag | Active defragmentation | 1 | 2 | 2 | 5 | `target/redis/redis.conf:2339` | none local |
| resharding-ops | Running resharding and adding shards (`redis-cli --cluster`) | 1 | 3 | 2 | 6 | `target/redis/src/cluster.c#clusterCommand` | none local |
| server-hardening | protected-mode, rename-command, TLS certificates, bind addresses | 1 | 3 | 2 | 6 | `target/redis/redis.conf:112`, `target/redis/redis.conf:1107` | none local |

## Failure modes

| Concept | What breaks | Symptom | Signal that shows it |
|---|---|---|---|
| ttl-expiry | A plain SET on a key that had a TTL clears it; the key never expires | memory grows, stale data served forever | TTL −1 (`docs/evidence/basics.out`, confirmed) |
| data-types-choice | Two code paths use different types for the same key | errors on one path | `WRONGTYPE Operation against a key holding the wrong kind of value` (`docs/evidence/basics.out`, confirmed) |
| keys-vs-scan | KEYS on a large keyspace blocks every client; or one SCAN call treated as complete | latency spike for all clients; missing results | SLOWLOG entry for KEYS, 175 ms; SCAN returns 0 matches with a non-zero cursor (`docs/evidence/basics.out`, confirmed) |
| pipelining-rtt | One command per round trip over a slow network | requests take hundreds of ms | commands per batch in the tap; 0.586 s vs 0.007 s (`docs/evidence/basics.out`, confirmed) |
| atomic-commands | GET, compute, SET from concurrent workers | counters and stock come out low | final value 677 of 2000 (`docs/evidence/basics.out`, confirmed) |
| connection-reuse | A new client per request opens a new connection each time | connection churn, `connected_clients` and `total_connections_received` climbing | `INFO stats total_connections_received`; 50 connections for 50 requests (`docs/evidence/basics.out`, confirmed) |
| lists-queues | RPOP then crash loses the job; LMOVE keeps it in a processing list | jobs silently vanish | list contents after a crash (`docs/evidence/extras.out`, confirmed) |
| consumer-groups | Worker dies; its entries stay pending forever because `>` only returns new ones | orders stuck, never processed | `XPENDING` count and idle time (`docs/evidence/streams_pubsub.out`, confirmed) |
| pubsub | Messages published while nobody listens are gone; a slow subscriber is disconnected | lost events | PUBLISH return 0; `client_output_buffer_limit_disconnections` (`docs/evidence/streams_pubsub.out`, confirmed) |
| keyspace-notifications | Code waits for expired events that are off by default, or arrive late | cleanup never happens or happens late | `notify-keyspace-events ""`; event 298 ms after a 200 ms TTL (`docs/evidence/streams_pubsub.out`, confirmed) |
| cache-aside | Cached values written with no TTL, or the TTL lost on a later SET | stale pages for ever | TTL −1 on cache keys (`docs/evidence/basics.out`, confirmed) |
| cache-stampede | A hot key expires and every request rebuilds it from the database | database overload at expiry | database calls per miss; 686 calls for 50 keys (`docs/evidence/client_patterns.out`, confirmed) |
| cache-invalidation | A reader refills the cache from a stale source between write and delete | stale values after updates | value read from a replica right after a write is old (`docs/evidence/replication.out`, confirmed) |
| rate-limiting | INCR then EXPIRE in two calls; the EXPIRE never runs | the user is limited for ever | limiter key with TTL −1 (`docs/evidence/client_patterns.out`, confirmed) |
| distributed-locks | Lock expires while the holder still works; holder deletes someone else's lock | double booking | `LockNotOwnedError`; two holders (`docs/evidence/atomicity.out`, confirmed) |
| fencing-tokens | The resource accepts writes from a holder whose lock expired | double booking despite the lock | token sequence 1, 2, 3 and the stale write accepted (`docs/evidence/atomicity.out`, confirmed) |
| idempotency | A retried write runs twice | duplicate orders, double counts | counter 2 after one call (`docs/evidence/client_patterns.out`, confirmed) |
| multi-exec | A runtime error in a transaction; the other commands still apply | half-applied updates | EXEC reply with an error element; stock decremented (`docs/evidence/atomicity.out`, confirmed) |
| watch-cas | Code ignores `WatchError` or does not retry | lost updates or failed requests | `WatchError` (`docs/evidence/atomicity.out`, confirmed) |
| lua-scripts | A script reads keys not passed in KEYS | works standalone, breaks in a cluster | CROSSSLOT / RedisClusterException on EVAL (`docs/evidence/cluster.out`, confirmed) |
| script-cache | EVALSHA after a restart, flush or failover | every call fails | `NoScriptError: No matching script` (`docs/evidence/atomicity.out`, confirmed) |
| long-scripts | A slow script blocks the server | every client gets BUSY | `BUSY Redis is busy running a script` (`docs/evidence/atomicity.out`, confirmed) |
| maxmemory-eviction | allkeys-* evicts sessions along with cache; volatile-* with no TTLs refuses writes | users logged out; or writes fail | `evicted_keys` in INFO stats; sessions missing (`docs/evidence/memory.out`, confirmed) |
| oom-errors | Memory full under noeviction or volatile-* with nothing to evict | writes fail, reads work | `OutOfMemoryError: command not allowed when used memory > 'maxmemory'` (`docs/evidence/memory.out`, confirmed) |
| big-keys | O(n) command or DEL on a huge key | latency spike for everyone | SLOWLOG; DEL 182 ms (`docs/evidence/memory.out`, confirmed) |
| unlink-lazyfree | DEL frees synchronously | spike when deleting big keys | 182 ms vs 0.94 ms (`docs/evidence/memory.out`, confirmed) |
| no-persistence | Data that matters stored on a Redis with no persistence | everything gone after a restart | `DBSIZE` 0 after restart (`docs/evidence/memory.out`, confirmed) |
| aof-fsync | `appendfsync no` or everysec on an OS crash | the last second of writes lost | AOF settings in `CONFIG GET`; evidence shows a process crash keeps everything (`docs/evidence/memory.out`, confirmed) |
| rdb-snapshots | Only RDB; crash between saves | writes since the last save lost | keys after restart (`docs/evidence/memory.out`, confirmed) |
| timeouts-retries | Timeout shorter than a server stall; the default retry resends a non-idempotent write (clients built with `Redis()`), or raises although the write ran (clients built with `from_url()`) | a write applied twice although the call returned once; or an error for a write that happened | counter 2 and 2 INCRBY in the tap; `TimeoutError` with the counter at 1 (`docs/evidence/client_patterns.out`, `docs/evidence/engine_spike.out`, confirmed) |
| connection-pools | Pool smaller than concurrency; or BlockingConnectionPool waits | `MaxConnectionsError` or timeouts under load | `MaxConnectionsError: Too many connections` (`docs/evidence/client_patterns.out`, confirmed) |
| maxclients | Too many clients across all processes | new connections refused | `MaxClientsReachedError: max number of clients reached` (`docs/evidence/client_patterns.out`, confirmed) |
| acl-auth | Shared default user with all permissions; or wrong credentials | blast radius of one leaked password; app fails to start | `NoPermissionError`, `AuthenticationError` (`docs/evidence/extras.out`, confirmed) |
| slowlog-latency | Slow commands go unnoticed | p99 latency high | SLOWLOG entries (`docs/evidence/basics.out`, confirmed) |
| async-replication | Read after write on a replica, or failover before replication | stale reads; lost writes | replica returns None; `master_repl_offset` gap (`docs/evidence/replication.out`, confirmed) |
| read-replicas | Writes sent to a replica | errors | `ReadOnlyError` (`docs/evidence/replication.out`, confirmed) |
| wait-command | WAIT treated as a guarantee; it returns 0 and the write remains | write "not replicated" still visible, and still lost on failover | WAIT reply 0 (`docs/evidence/replication.out`, confirmed) |
| min-replicas | Replicas gone, writes refused | writes fail during network trouble | `NOREPLICAS Not enough good replicas to write` (`docs/evidence/replication.out`, confirmed) |
| sentinel-failover | Primary fails; writes fail until promotion and client reconnection | seconds of errors | ConnectionError for 2.7 s (`docs/evidence/replication.out`, confirmed) |
| sentinel-clients | Client pinned to an address instead of asking Sentinel | writes to a dead or demoted node | `MasterNotFoundError`, `ReadOnlyError` (`docs/evidence/replication.out`, confirmed) |
| split-brain | An isolated primary accepts writes; Sentinel promotes a replica; healing discards them | acknowledged bookings disappear | count 0 after healing; old primary role `slave` (`docs/evidence/replication.out`, confirmed) |
| hash-slots | Related keys on different shards | multi-key operations fail | `CLUSTER KEYSLOT` values (`docs/evidence/cluster.out`, confirmed) |
| hash-tags | Wrong or empty tag; or one tag for everything | CROSSSLOT, or one hot shard | KEYSLOT of `{}x` (`docs/evidence/cluster.out`, confirmed) |
| crossslot | MSET, transactions, scripts over keys in different slots | errors only in the cluster, not in development | `CROSSSLOT`, `CrossSlotTransactionError`, `RedisClusterException` (`docs/evidence/cluster.out`, confirmed) |
| moved-ask | Client without a slot map follows redirects on every call | extra round trips; errors from naive clients | MOVED / ASK in the tap (`docs/evidence/cluster.out`, confirmed) |
| cluster-pipelines | Pipeline assumed atomic across nodes | partial application on errors | commands split over 3 nodes (`docs/evidence/cluster.out`, confirmed) |
| cluster-failover | A primary dies; its slots are unavailable until a replica takes over | errors for a share of keys for seconds | ConnectionError for 4.0 s (`docs/evidence/cluster.out`, confirmed) |
| full-coverage | Default `cluster-require-full-coverage yes` stops all writes when a shard is lost; `no` gives partial service | whole outage vs partial | `cluster_state`; 67/33 (`docs/evidence/cluster.out`, confirmed) |
| topology-choice | Topology chosen for read scale when the need was durability, or the reverse | data loss or cost surprises in the first failure | the loss each evidence run shows (`docs/evidence/replication.out`, `docs/evidence/cluster.out`, `docs/evidence/multisite.out`, confirmed) |
| cross-site-replica | Region lost; replica promoted; writes in flight across the WAN gone | acknowledged payments missing | 1 of 200 present (`docs/evidence/multisite.out`, confirmed) |
| active-active | Both sites accept the same SET NX; last writer wins | two clients hold the same seat | both SET NX True; conflicts logged (`docs/evidence/multisite.out`, confirmed) |
| crdt-counters | Counters replicated as values instead of deltas | counts lost | 300 instead of 600 (`docs/evidence/multisite.out`, confirmed) |
| client-failover | The client fails over to a site whose Redis is still a replica | every write fails until someone promotes it | `ReadOnlyError` (`docs/evidence/extras.out`, confirmed) |
| redlock | A process pause or clock jump longer than the lock validity | two holders | `LockNotOwnedError` (`docs/evidence/atomicity.out`, confirmed for a single instance) |
| resharding-ops | Slot migration while clients hold an old slot map | redirects, brief errors | ASK / MOVED (`docs/evidence/cluster.out`, confirmed) |
| server-hardening | Server reachable without a password | anyone can read or flush data | `AuthenticationError` without credentials shows auth is on (`docs/evidence/extras.out`, confirmed) |

## Observable surface

| Source | How to read it | Latency | Attribution |
|---|---|---|---|
| Command tap in front of every node | RESP proxy records each command, its batch, reply and error (`server/benchtop/engines/redis/tap.py`) | immediate | one sandbox per run; records belong to that sandbox |
| Redis state | INFO, CONFIG GET, DBSIZE, TYPE, TTL, OBJECT ENCODING, MEMORY USAGE, SLOWLOG, XPENDING, CLUSTER SLOTS through the admin connection | immediate | sandbox-private servers with random passwords |
| Topology events | lab event log: failovers, kills, cuts, promotions, sync-agent conflicts (`server/benchtop/engines/redis/lab.py`) | immediate | per sandbox |
| Learner program | stdout, exit code and exceptions from the runner | at run end | run id |
| gigtix scenario | Prometheus metrics scraped by VictoriaMetrics; its own Redis INFO | 5–15 s | scenario instance per learner |

## Deliberate gaps

| Concept | Reason |
|---|---|
| resp3 | Protocol detail redis-py hides; mentioned where push messages matter (client-side caching). |
| io-threads | Server tuning, done by the people who run Redis. |
| defrag | Server tuning, done by the people who run Redis. |
| resharding-ops | Operator task; developers see its effects (MOVED/ASK) in the cluster lessons. |
| server-hardening | Operator task beyond ACL users; the ACL lesson covers what application teams control. |
| sets | Simple; used inside other lessons (rate limiting, Bloom comparison) without a lesson of its own. |
