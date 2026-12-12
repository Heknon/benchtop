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
    explanation: "The data fits one server and the load is tiny, so the need is failover, not capacity. Sentinel promotes a replica on its own once a quorum agrees the primary is down and a majority of Sentinels elects a leader (`sentinel.conf`: no failover can be performed in minority), and Sentinel-aware clients follow it. A restarted single server is down until it has loaded its data, and gone if its machine is. Cluster also fails over, but adds slot routing and cross-slot limits for capacity this brief does not need. A replica in another region does not promote itself."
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
    explanation: "Neither the memory nor the write rate fits one primary: Redis runs commands on one thread, and replicas do not take writes (they refuse them with READONLY). Cluster splits the 16,384 slots across primaries, so data and writes scale with the number of shards; each shard has its own replica for failover. Active-active does not split anything: each site holds all the data and applies every write, its own and the other site's."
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
    explanation: "With a plain cross-site replica, the primary acknowledges each payment before it crosses the WAN, so a region loss takes the last few hundred milliseconds of payments with it (**Losing a region** measured tens). `WAIT 1 <timeout>` returns only once the replica has confirmed the write, at the cost of a WAN round trip, which is what the brief allows; a `WAIT` that times out must be treated as not confirmed. Sentinels all in region A die with it. Active-active replicates asynchronously too: a region loss still loses what had not crossed."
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
    explanation: "Writing in both regions through an outage is what active-active is for. Counts survive it as counters that merge increments (a CRDT counter, as Redis Enterprise Active-Active documents, or one key per region summed at read time, as **Counters across sites** built), and things that must have one owner, like a basket or a lock, live in the user's home region. With a single primary, North American writes stop when the Atlantic link does. A cluster split across regions keeps some slots' primaries on the far side, and the side without a majority of primaries stops taking writes. A nightly job is far staler than a second."
hints:
- "For each brief, first ask what must keep working, and through what: a dead server, a dead region, a cut link."
- "Then ask what a write costs and when it is acknowledged: one primary, every shard, a WAN round trip, or none."
---

Every topology is an answer to three questions: what must keep working when something
fails, which acknowledged writes may be lost when it does, and what each write costs.

| Topology | What it adds | What it does not change |
|---|---|---|
| Primary + replicas + Sentinel | automatic failover inside a site; replicas can serve (stale) reads | one primary takes every write; asynchronous replication loses the last writes on failover |
| Redis Cluster | data and writes split across primaries by hash slot | each shard still fails over like a replicated pair; multi-key commands need one slot |
| Cross-site replica | a full copy in another region, local reads there | writes still cross to one primary; promotion is manual and loses what had not crossed |
| Active-active | writes accepted in every site, through a WAN cut | conflicts: same-key writes need a merge rule; locks need one owner |

Some mechanisms decide the answers:

- **Sentinel needs a majority.** A failover starts only when a quorum of Sentinels
  agrees the primary is down and a majority of all Sentinels elects one of them to run it.
  Where the Sentinels are placed decides which failures they can act on.
- **Replication is asynchronous.** A primary acknowledges a write before any replica has
  it. `WAIT numreplicas timeout` blocks the client until that many replicas confirm the
  write, or the timeout passes.
- **Replicas do not take writes,** and Redis runs commands on one thread per server, so a
  primary's write rate is the ceiling of every topology with one primary.
- **Active-active here is a simulation.** This course's lab replicates between two
  open-source servers with last-writer-wins per key. Redis Enterprise's Active-Active is
  built on CRDTs, with merge rules per data type (counters merge increments, sets merge
  members); the lab does not run it, and the briefs only rely on what its documentation
  states.

Answer each brief with the cheapest topology that meets everything it asks for.
