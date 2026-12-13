---
title: Replicas, Sentinel or Cluster?
summary: Pick a topology for five systems, and say what each choice costs when something fails.
kind: quiz
minutes: 5
stage: judgment
concepts: [topology-choice, hash-slots, sentinel-failover]
assumes: []
sources:
- "target/redis/redis.conf:1611"
- "target/redis/redis.conf:1741"
- "target/redis/sentinel.conf:80"
- "target/redis/src/cluster.h#keyHashSlot"
quiz:
  questions:
  - id: sessions
    prompt: |
      A login service keeps 3 GB of sessions in Redis. One server handles the
      load with room to spare. A machine failure must not log everyone out, and
      nobody should have to be paged to bring the service back.

      Which setup fits best?
    options:
    - {id: aof, label: "One server with `appendonly yes`, restarted by the orchestrator when it dies"}
    - {id: sentinel, label: "A primary, two replicas and three Sentinels; clients connect through Sentinel"}
    - {id: cluster, label: "A Redis Cluster of three primaries, each with a replica"}
    - {id: replica, label: "A primary and one replica; clients switch to the replica's address when the primary fails"}
    answer: sentinel
    explanation: "The data fits one server, so nothing needs sharding: the need is automatic failover, which is what Sentinel adds to replicas. A single server with AOF keeps the data but the service is down until the process or machine comes back (and a lost machine takes its disk with it). A replica without Sentinel has the data, but nothing promotes it: `REPLICAOF NO ONE` is a manual step, and clients still need to learn the new address. A cluster would also fail over, at the price of the multi-key rules for no benefit at 3 GB."
  - id: big
    prompt: |
      An analytics service needs 400 GB in memory and about 300,000 writes a
      second, several times what one Redis server's single command thread
      handles on its hardware.

      What does it need?
    options:
    - {id: replicas, label: "One primary with four replicas, and the writes spread over the replicas"}
    - {id: sentinel, label: "A primary, replicas and Sentinel, on the largest machine available"}
    - {id: cluster, label: "A cluster with enough primaries to split the data and the writes, each with a replica"}
    - {id: pipeline, label: "One primary, with every client pipelining its writes in batches of 1,000"}
    answer: cluster
    explanation: "Replicas copy the whole dataset and are read-only: they add memory for copies and read capacity, never write capacity or room for more data. Only sharding splits both, and Redis Cluster is the sharding Redis offers (16,384 slots over the primaries). Pipelining cuts round trips, not the work the single command thread does per write. Each primary still needs a replica, or one dead machine takes its share of the data offline."
  - id: crossslot
    prompt: |
      The analytics job moves to the cluster. Every night it runs
      `SUNIONSTORE tags:all tags:1 tags:2 ... tags:5000`, one set per customer.
      What happens?
    options:
    - {id: client, label: "redis-py's `RedisCluster` sends each node its share and merges the results"}
    - {id: refused, label: "It is refused; one hash tag on every key would fix it, on one shard"}
    - {id: works, label: "It runs: the node holding `tags:all` fetches the other sets from their nodes"}
    - {id: pipeline, label: "It runs if sent through a non-transactional pipeline, which splits it per node"}
    answer: refused
    explanation: "A multi-key command needs every key in one slot: the 5,001 keys hash to slots all over the cluster, so the server answers CROSSSLOT (redis-py raises before sending). No node fetches keys from another, and a pipeline splits separate commands, not one command's keys. Tagging every key `{tags}:...` makes it run, but puts all 5,001 sets in one slot on one primary, which is the hot shard the cluster was meant to avoid. The usual answer is to compute the union in the job, reading the sets, or to keep such aggregates in their own small key family."
  - id: quorum
    prompt: |
      To save money, a team runs two machines: A hosts the primary and a
      Sentinel, B hosts the replica and a Sentinel. The Sentinels are
      configured with quorum 1. Machine A loses power.

      What happens?
    options:
    - {id: promote, label: "Sentinel B marks the primary down and promotes the replica (quorum 1 is met)"}
    - {id: nofail, label: "Sentinel B marks the primary down but cannot start a failover"}
    - {id: both, label: "Sentinel B promotes the replica, and A comes back as a second primary"}
    - {id: wait, label: "Sentinel B waits `failover-timeout`, then promotes the replica on its own"}
    answer: nofail
    explanation: "The quorum only decides when the primary is considered objectively down. To start a failover a Sentinel must also be elected leader by a majority of all the Sentinels it knows: 2 of 2 here, and only one is alive. So no failover happens in exactly the case it was bought for. Three Sentinels on three machines (quorum 2) survive the loss of any one, which is why the lab, and every production guide, runs three."
  - id: loss
    prompt: |
      A payment service writes through Sentinel to a primary with two
      replicas, with default settings. The primary's machine dies. Which
      statement is true?
    options:
    - {id: none, label: "No acknowledged write is lost: the replica Sentinel promotes has every write"}
    - {id: some, label: "Writes acknowledged in the last moment before the crash can be missing on the new primary"}
    - {id: all, label: "Every write since the last RDB snapshot is lost, because replicas sync from snapshots"}
    - {id: aof, label: "Nothing is lost as long as the replicas run with `appendonly yes` and fsync always"}
    answer: some
    explanation: "Replication is asynchronous: the primary acknowledges a write and streams it afterwards, so writes in that gap exist only on the dead primary. Sentinel promotes the replica with the most replicated data, which narrows the gap but cannot close it. A snapshot is only used for the initial full sync, not for every write. AOF on the replicas makes the replicas durable, not the primary's unreplicated tail. `WAIT` tells a client whether its write reached a replica, and `min-replicas-to-write` limits how long a cut-off primary keeps accepting writes."
---

Choosing a Redis topology is an engineering trade-off, not a ladder where you always climb
to the most complex option. Each layer solves a specific bottleneck and introduces its own
operational rules:

| Topology | What it solves | What it still cannot do |
|---|---|---|
| **Primary + replicas** | Offloads read traffic and keeps hot copies of the dataset | No automatic failover; replicas are read-only and lag asynchronously |
| **Replicas + Sentinel** | Adds automated failure detection, quorum-based promotion, and client discovery | Still bounded by one primary's RAM and single-threaded write throughput |
| **Redis Cluster** | Splits memory and writes across primaries (16,384 hash slots), each with replicas | Multi-key operations require one slot; clients must handle redirects and partial outages |

Across this track, you ran five real failure modes against live topologies: a stale
replica, a partitioned primary, a killed primary, a migrating slot, and a dead shard.

In the five scenarios below, match each workload to the simplest topology that meets its
requirements, and reason through what actually happens when a machine or network link
fails.
