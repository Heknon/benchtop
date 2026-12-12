---
title: The dual-write problem
summary: Predict, then measure, what a crash between a database commit and a produce does to the database and the topic, in both orders.
kind: experiment
stage: failure
minutes: 8
concepts: [outbox-cdc, delivery-semantics]
assumes: [An idempotent sink]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java
experiment:
  hypothesis: A service that commits each order to its database and produces its event in the same request, waiting for both, keeps the two in agreement even when it is killed; no order ends up in only one of them.
  steady_state:
    backend: victoriametrics
    query: 'max(orders_trial{trial="dual-writes",metric="mismatched"})'
    label: orders in only one of database and topic
    threshold: 0
  baseline_s: 30
  inject: {lab: {trial: dual-writes, phase_s: 25, kill_min_s: 1, kill_max_s: 3}}
  duration_s: 80
  recovery_s: 25
quiz:
  questions:
    - id: outcome
      kind: outcome
      prompt: Did the hypothesis hold?
      options:
        - {id: held, label: Held}
        - {id: rejected, label: Rejected}
        - {id: aborted, label: Aborted}
      explanation: "Two writes to two systems are not atomic, whichever comes first, and waiting for both does not change that: a kill between them leaves one done and the other not. One phase is enough to break the hypothesis."
    - id: dbfirst
      kind: value
      prompt: In the first phase (commit the row, then produce), how many orders ended up in only one place?
      window: [70, 86]
      options:
        - {id: few, label: "0 to 5", min: -1, max: 5.5}
        - {id: some, label: "6 to 20", min: 5.5, max: 20.5}
        - {id: many, label: "21 to 60", min: 20.5, max: 60.5}
        - {id: most, label: "More than 60", min: 60.5, max: 1000000}
      explanation: "On this lab three runs measured 2, 0 and 1, from 12 to 14 kills each, all of them rows without events. The kill has to land after the commit and before the produce request leaves the process, a window of microseconds; once the request is on the wire, the broker writes the event even if the process is dead before the acknowledgement. Rare is not never: each of those rows is an order no downstream system will ever hear about."
      hint: Read the line after the first value appears, before the second phase reports.
    - id: producefirst
      kind: value
      prompt: In the second phase (produce and wait, then commit the row), how many orders ended up in only one place?
      window: [98, 115]
      options:
        - {id: few, label: "0 to 5", min: -1, max: 5.5}
        - {id: some, label: "6 to 20", min: 5.5, max: 20.5}
        - {id: many, label: "21 to 60", min: 20.5, max: 60.5}
        - {id: most, label: "More than 60", min: 60.5, max: 1000000}
      explanation: "Three runs measured 11, 12 and 13, from 12 to 14 kills: nearly one per kill. The service spends most of each order waiting for the broker's acknowledgement, and a kill there leaves an event the broker has written for a row that is never committed."
      hint: Read the line after the second value appears, near the end of the run.
    - id: kind
      prompt: What kind of mismatch did the second phase leave behind?
      options:
        - {id: events, label: "Events for orders the database does not have"}
        - {id: rows, label: "Orders in the database with no event"}
        - {id: dupes, label: "The same event written twice for one order"}
        - {id: mixed, label: "About as many of each of the first two kinds"}
      answer: events
      explanation: "Producing first means a crash after the produce and before the commit leaves an event announcing an order that does not exist. Downstream services ship, bill or email for it. The first phase leaves the opposite: real orders that nobody downstream hears about."
---

The order service handles a checkout in two steps: insert the order into its
database, then produce an `OrderPlaced` event. It waits for the database
commit and for the broker's acknowledgement, and it has never lost an order
in testing. In production, pods get killed: by deploys, by the OOM killer, by
node drains.

## Two writes, no transaction

The database and Kafka are separate systems. No transaction covers both:
Kafka's transactions cover Kafka partitions only. Whatever order you write
them in, there is a moment when one write is done and the other is not.

```text
db-first:      commit row ---- kill? ---- produce, wait for ack
produce-first: produce, wait for ack ---- kill? ---- commit row
```

Waiting for both does not help; it only tells you, in the process that is
about to die, that the first one succeeded. Retrying after a restart does not
help either: the restarted process does not know what the dead one had done.

## The experiment

The `dual-writes` trial plays the service with a child process that, for each
order, commits a row to a SQLite table and produces an event with
`acks=all`, waiting for each (`flush`). Every 1 to 3 seconds the trial kills
the child with SIGKILL, with no chance to clean up, and starts a new one with
fresh order ids. After 25 seconds it compares the table with the topic and
publishes `mismatched`: orders that are in exactly one of them. The first
phase writes the database first, the second produces first.

The fixes, an outbox table written in the same database transaction and
relayed to Kafka (often by a Kafka Connect source connector reading the
database's change log), come in the next lesson.

## Common traps

- **Trusting tests without kills.** A clean shutdown finishes both writes;
  only a kill between them shows the problem.
- **Choosing the order that seems safer.** Each order fails in its own way:
  lost events or phantom events.
- **Compensating after the fact.** A reconciliation job that compares the
  two later finds the damage after downstream systems have acted on it.

## Try it

Predict both numbers before you start: how many orders out of a few thousand
end up in only one place, in each phase. Then start the experiment and watch
the `mismatched` line.

### What to look for

The `phase` changes from 1 to 2 about halfway. `mismatched` first appears
when phase 1 ends, and changes when phase 2 ends.
