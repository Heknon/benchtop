---
title: Choosing a topology
summary: Four design briefs, four topologies. Match each to what it must survive, what it may lose and what it costs.
kind: quiz
minutes: 8
stage: judgment
concepts: [topology-choice, active-active, cross-site-replica]
assumes: []
sources:
- "target/redis/sentinel.conf:92"
- "target/redis/redis.conf:1611"
- "docs/evidence/multisite.py"
quiz:
  questions:
  - id: sessions
    prompt: |
      **Brief 1.** gigtix keeps login sessions and cached event pages in
      Redis: 6 GB of data, about 2,000 commands a second, one region. If a
      server dies, logins must keep working within a few seconds without
      anyone being paged. Losing the last second of session writes is
      acceptable. Which topology fits?
    options:
    - {id: aof, label: "One server with `appendonly yes`, restarted by its supervisor if it dies"}
    - {id: sentinel, label: "A primary and two replicas, with three Sentinels on separate machines"}
    - {id: cluster, label: "Redis Cluster: three primaries, each with one replica"}
    - {id: crosssite, label: "A primary in this region and a replica in a second region"}
    answer: sentinel
    explanation: "At 6 GB and 2,000 commands/s, the workload easily fits on one Redis primary, so sharding adds complexity you do not need. Sentinel solves the actual requirement — unattended failover inside one region — once a quorum agrees the primary is unreachable and a majority of Sentinels elects a leader (`sentinel.conf`: a minority cannot fail over). A single restarted server stays down while reloading its AOF and cannot survive host loss. Redis Cluster also fails over, but adds slot routing and cross-slot restrictions for capacity this brief does not need. A cross-site replica does not auto-promote."
  - id: leaderboard
    prompt: |
      **Brief 2.** A ticket-drop service keeps live seat maps and a
      leaderboard: 300 GB in memory and 400,000 writes a second at peak, in
      one region. A minute of lost leaderboard updates after a failure is
      acceptable. Which topology fits?
    options:
    - {id: replicas, label: "One primary on the largest machine available, with four replicas taking writes"}
    - {id: cluster, label: "Redis Cluster with enough primaries to split the data and the writes"}
    - {id: active, label: "Two active-active sites, each taking half of the writes"}
    - {id: sentinel, label: "A primary with replicas and Sentinel, with the data compressed to fit"}
    answer: cluster
    explanation: "Redis executes commands on a single main thread per process, and replicas reject writes with `READONLY`, so neither 300 GB nor 400,000 writes/s fits cleanly on a single primary. Redis Cluster partitions the 16,384 hash slots across multiple primaries, scaling both memory and write throughput horizontally while giving each shard its own replica for failover. Active-active does not shard capacity: every active site stores the entire dataset and must apply both local and replicated writes."
  - id: payments
    prompt: |
      **Brief 3.** A payments service runs in two regions 40 ms apart, with
      Redis holding captured payments until a nightly export. Losing an
      acknowledged payment when a whole region goes is not acceptable.
      Adding about 100 ms to each payment write is acceptable. Which design
      fits?
    options:
    - {id: replica, label: "A primary in region A, a replica in region B, promoted by a runbook"}
    - {id: sentinel, label: "A primary and replica in region A, three Sentinels in region A"}
    - {id: active, label: "Two active-active sites, so each region writes its own payments locally"}
    - {id: wait, label: "A primary in region A, a replica in region B, and `WAIT 1` after each payment"}
    answer: wait
    explanation: "Plain cross-site replication is asynchronous: the primary acknowledges each payment before it crosses the WAN, so a regional outage drops whatever was still in flight (as you measured in **Losing a region**). Calling `WAIT 1 <timeout>` after each write blocks until region B's replica confirms receipt, trading a WAN round trip (~80–100 ms) for zero lost acknowledged payments on failover — provided timeouts are treated as unconfirmed. Sentinels placed solely in region A disappear with region A, and active-active replication is still asynchronous across the WAN."
  - id: global
    prompt: |
      **Brief 4.** A fan app shows a global like count per gig and keeps each
      user's basket. Users are in Europe and North America, and each region
      must keep taking writes during a transatlantic outage. Users are fine
      with a like count a second out of date. Which design fits?
    options:
    - {id: replica, label: "A primary in Europe and a replica in North America, writes sent to Europe"}
    - {id: active, label: "Active-active in both regions: likes as a merged counter, baskets owned by the home region"}
    - {id: cluster, label: "One Redis Cluster with half its primaries in each region"}
    - {id: separate, label: "A separate Redis per region, with the like counts added up by a nightly job"}
    answer: active
    explanation: "Accepting writes on both sides of a severed transatlantic link is the exact problem active-active solves. Global likes fit a conflict-free counter (CRDT delta merging, as Redis Enterprise Active-Active documents, or per-region keys summed on read as in **Counters across sites**), while single-owner state like a user's basket stays anchored to the user's home region. With one primary in Europe, North America loses writes during a WAN cut. A Redis Cluster stretched across two regions stalls whenever a partition leaves a side without a majority of primaries, and a nightly batch job misses the 1-second freshness requirement by hours."
hints:
- "Start with the failure domain: what must stay writable during a dead server, a dead region, or a cut WAN link?"
- "Then check the ceiling and cost: does the write rate fit one primary, and can the app afford a WAN round trip on every write?"
---

Every Redis topology is a trade-off along four axes: **failure domain** (what can die without stopping writes), **scale ceiling** (whether data and write throughput fit one primary), **RPO** (how many acknowledged writes can be lost on failover), and **write latency** (whether writes stay local or wait on a WAN round trip).

```text
Need writes in both regions through a WAN cut?
  |-- Yes -> Active-active (CRDTs + home-site locks)
  +-- No  -> Fits in one primary's RAM & write CPU?
               |-- No  -> Redis Cluster (sharded primaries)
               +-- Yes -> Need a copy in a second region?
                            |-- Yes -> Cross-site replica
                            |          (+ WAIT for RPO=0)
                            +-- No  -> Primary + Sentinel
```

| Topology | What it solves | What it cannot change |
|---|---|---|
| Primary + replicas + Sentinel | Automatic failover inside one region; replicas offload (stale) reads | One primary handles all writes; async replication still loses the last writes on failover |
| Redis Cluster | Splits 16,384 hash slots across primaries to scale RAM and write rate | Each shard still replicates asynchronously; multi-key commands must share one slot |
| Cross-site replica | Full copy in a second region for local reads and regional disaster recovery | Writes still cross the WAN to one primary; promotion is manual and drops in-flight writes unless paired with `WAIT` |
| Active-active | Local writes in every region that survive a WAN partition | Concurrent writes conflict: counters need mergeable designs, and locks still need a single home site |

## Four constraints that decide the architecture

- **Sentinel requires a majority.** Failover happens only when a quorum of Sentinels agrees the primary is down and a majority of all configured Sentinels elects a leader. Placing all Sentinels inside the primary's region means they vanish with that region.
- **Replication is asynchronous by default.** A primary replies `OK` before replicas receive the command. `WAIT numreplicas timeout` lets you trade latency for durability by blocking until `numreplicas` confirm the write (or the timeout expires).
- **One primary means one command thread.** Replicas refuse writes (`READONLY`), and Redis executes commands on a single thread per server. Whenever memory or write throughput outgrows one node, only sharding (Redis Cluster) scales it — active-active duplicates the full write stream on every site.
- **Active-active is not magic.** Open-source Redis has no built-in active-active replication; this course's labs simulate it with a sync agent between two open-source servers. Redis Enterprise provides CRDT-based Active-Active databases that merge data types (such as counters, sets, and hash fields) across regions. These labs do not run Redis Enterprise, and the briefs below rely only on its documented merge semantics.

Choose the simplest topology that satisfies every constraint in each brief.

