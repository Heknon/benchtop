---
title: When a broker dies mid-write
summary: Kill a partition's leader while an acks=1 and an acks=all producer write to it, and measure the stall and the losses.
kind: experiment
stage: failure
minutes: 12
concepts: [replication-acks, delivery-timeout, unclean-election]
assumes: [acks, replicas and min.insync.replicas]
sources:
  - docs/evidence/client_failure_modes.py
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
tools: [victoriametrics:explore]
experiment:
  hypothesis: With two of three replicas still running, writes keep flowing when the partition's leader is killed; neither producer goes more than 2 s without a successful delivery report.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="broker-loss",metric="stall_s"})'
    label: longest gap in successful deliveries after the kill (s)
    threshold: 2
  baseline_s: 30
  inject: {lab: {trial: broker-loss, rate: 1000, before_s: 8, down_s: 12, after_s: 6}}
  duration_s: 60
  recovery_s: 30
quiz:
  questions:
    - id: stall
      kind: value
      prompt: How long did the producers go without a successful delivery after the leader was killed?
      window: [75, 90]
      unit: " s"
      options:
        - {id: none, label: "Under 2 s", max: 2}
        - {id: short, label: "2 to 5 s", min: 2, max: 5}
        - {id: long, label: "5 to 15 s", min: 5, max: 15}
        - {id: very, label: "15 s or more", min: 15}
      hint: Read the line once it steps up, near the end of the fault window.
      explanation: >-
        A killed broker sends no goodbye. The controllers notice it only when its heartbeats
        stop for `broker.session.timeout.ms` (9 s by default), then fence it and elect a new
        leader from the ISR. Until then, producers retry against a leader that is gone.
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: >-
        Replication keeps the data and lets another replica lead, but the switch is not
        instant: it waits for the controllers to declare the broker dead. Durability and
        availability are different promises.
    - id: lost
      prompt: |
        In Explore, compare `lost_acks1` and `lost_acksall` (acknowledged records missing from
        the topic afterwards). Which statement holds for every run of this experiment?
      options:
        - {id: all-safe, label: "acks=all cannot lose an acknowledged record here; acks=1 can, by the unreplicated tail"}
        - {id: both-safe, label: "Neither can ever lose one: replication factor 3 protects both settings alike"}
        - {id: one-always, label: "acks=1 always loses the records written during the 12 s the broker was down"}
        - {id: all-loses, label: "acks=all loses more, because its retries are what get dropped at election"}
      answer: all-safe
      hint: For each setting, ask what had to happen on the followers before the producer got its acknowledgement.
      explanation: >-
        acks=all acknowledges only after every in-sync replica has the record, so the new
        leader has it. acks=1 acknowledges as soon as the leader has written it; records the
        followers had not fetched yet are truncated when the old leader rejoins. On this lab's
        loopback network the followers trail by milliseconds, so in five runs acks=1 lost 0
        records; across racks or under load the tail is larger. Zero in a test is not a
        guarantee.
    - id: timeout
      prompt: |
        Both producers used a 30 s delivery timeout and got no failed reports. What would a
        producer with `delivery.timeout.ms=5000` have seen during the stall?
      options:
        - {id: timedout, label: "_MSG_TIMED_OUT reports for records stuck behind the dead leader"}
        - {id: nothing, label: "Nothing different: the timeout only counts time on the network"}
        - {id: rerouted, label: "Its records re-sent to another partition with a live leader"}
        - {id: fatal, label: "A fatal error that closes the producer until it is restarted"}
      answer: timedout
      hint: The delivery timeout covers every retry. How long did the stall last?
      explanation: >-
        delivery.timeout.ms bounds the whole life of a record, retries included. A stall
        longer than it fails records back to the application, which then has to keep and
        replay them. Size the timeout above the failover time you expect.
    - id: unclean
      prompt: Had the topic allowed unclean leader election, when would it have mattered?
      options:
        - {id: no-isr, label: "Only if no in-sync replica was left to take over from the dead leader"}
        - {id: every, label: "On every leader change, making each election skip the ISR check"}
        - {id: faster, label: "Here: the new leader would have been chosen without the 9 s wait"}
        - {id: never, label: "Never: KRaft clusters ignore the setting altogether"}
      answer: no-isr
      hint: Unclean election is a last resort. When is it the only choice?
      explanation: >-
        An unclean election picks a replica outside the ISR when none inside is available,
        trading acknowledged records for availability. With two in-sync followers alive, the
        clean election happened; the setting changes nothing about the detection delay.
---

A broker dies without warning — power loss, kernel OOM kill, or a VM
terminating mid-request. Every partition it led suddenly has no leader while
producers are actively streaming records to it.

Every service owner immediately asks two questions: **did we lose any record
the cluster told us was saved?** and **how long did writes stall while the
cluster recovered?**

### What happens between crash and recovery

Five mechanisms work together to determine both the stall and any data loss:

```text
leader killed -> heartbeats stop -> session timeout expires
  -> controller elects ISR leader -> clients refresh & retry
```

- **Acknowledgment level (`acks`):** An `acks=1` producer receives a delivery
  report as soon as the leader appends the record locally. An `acks=all`
  producer waits until every replica in the ISR has copied it.
- **Replication lag:** Followers fetch records from the leader continuously,
  not synchronously with disk writes. Any record the leader has written — but
  followers have not fetched yet — lives on only one broker.
- **Failure detection:** In KRaft mode, every broker sends periodic heartbeats
  to the controller quorum. A hard-killed broker sends no shutdown signal; the
  controllers declare it dead only after `broker.session.timeout.ms` passes
  without a heartbeat, then fence it and elect a new leader from the ISR.
- **Log truncation on rejoin:** When the crashed broker eventually restarts, it
  rejoins as a follower and truncates its log to match the new leader's,
  discarding any unreplicated tail the new leader never had.
- **Producer retries and timeout:** While leadership is in flux, produce
  requests fail with retriable errors such as `NOT_LEADER_OR_FOLLOWER` or
  connection timeouts. The producer refreshes cluster metadata and retries
  automatically until `delivery.timeout.ms` expires.

> [!NOTE]
> Durability ("no acknowledged record is lost") and availability ("writes
> keep flowing without interruption") are separate guarantees. Replication
> provides failover, not instantaneous failure detection.

## What this experiment does

The `lab` service runs a live failover trial on a dedicated 1-partition topic
with replication factor 3, `min.insync.replicas=2`, and unclean leader election
disabled:

```text
 0s       30s   38s          50s     56s     90s     120s
 |-base---|-run-|-leader dead|-start-|-check-|-recov-|
           two producers writing 1000 records/s each
```

1. Two producers — one with `acks=1` and one with `acks=all` (idempotence
   disabled) — stream numbered records to the partition at 1,000 records/s
   each.
2. After 8 s, the trial sends `SIGKILL` to the partition's leader broker while
   both producers keep writing.
3. After 12 s offline, the killed broker restarts; both producers write for
   6 s more, flush, and the trial reads the entire partition back to verify
   which acknowledged records survived.

For each producer, the trial publishes counts of `acknowledged`, `failed`, and
`lost` (acknowledged by the broker, yet missing from the topic afterward),
along with `stall_s`: the longest gap after the kill without a successful
delivery report. That stall metric is the steady-state chart.

Before pressing Start, think through two predictions: what each producer must
wait for before acknowledging a record, and what has to happen before the
controller elects a replacement leader.

## Try it

Press **Start experiment**. The steady-state line remains at `0` until the
trial finishes reading the partition back and publishes the measured stall.
Open Explore for `orders_trial{trial="broker-loss"}` to inspect the per-producer
metrics (`lost_acks1`, `lost_acksall`, `acknowledged`, and `failed`).

### What to look for

Note the value `stall_s` settles to once the trial completes, and compare the
`acknowledged`, `failed`, and `lost` metrics for the `acks=1` and `acks=all`
producers side by side in Explore.
