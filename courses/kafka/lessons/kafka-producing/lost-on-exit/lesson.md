---
title: The records lost at exit
summary: Fix a batch job that reports success while every record it produced dies with the process.
kind: code
stage: failure
minutes: 7
concepts: [producer-delivery]
assumes: [Delivery reports, poll and flush]
sources:
  - docs/evidence/client_failure_modes.py
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
kafka:
  topics:
    - {name: price-changes, partitions: 3}
runtime:
  timeout: 45
hints:
  - Read the lines librdkafka prints on stderr as the program ends. What does it say about the queue?
  - Where do records wait between `produce()` and the broker, and what happens to that memory when the process exits?
  - "`flush()` returns a number. What does a non-zero result mean for a job that is about to report success?"
checks:
  - id: all-published
    type: records
    title: "All 1000 price changes are on `price-changes`"
    topic: price-changes
    sequence: seq
    from: 0
    to: 999
    count: 1000
    pass: "`price-changes` holds all 1000 price changes, seq 0 to 999."
  - id: clean
    type: exit
    title: The job exits cleanly
    pass: The job exited 0.
---

A nightly job publishes the day's price changes. It runs in a container that
exits when the script returns. Its log says "published 1000 price changes",
the exit code is 0, and the topic is empty. The only clue is a line on stderr:

```text
%4|...|TERMINATE|rdkafka#producer-1| [thrd:app]: Producer terminating with
1000 messages (... bytes) still in queue or transit: use flush() to wait for
outstanding message delivery
```

`produce()` puts a record in librdkafka's local queue, in the process's memory,
and returns. A background thread sends batches from there, after `linger.ms`
(5 ms by default in librdkafka) and once it has connections and metadata. A
script that produces and returns right away exits in less time than that:
the queue, and every record in it, goes with the process. The starter does
exactly that: on this lab it exits 0 with 1000 records still queued, and the
topic holds none of them.

`flush(timeout)` blocks until every queued record has been delivered or failed,
serving delivery reports on the way, and returns the number of records still
queued when it gives up:

```python
remaining = producer.flush(30)
if remaining:
    sys.exit(f"{remaining} records were still queued after 30 s")
```

A long-running service needs the same at shutdown: on SIGTERM, stop producing,
flush with a timeout that fits the platform's grace period, then exit.

## Common traps

- **No flush at all.** Works in a REPL, where the process lives on; fails in a
  job or a container that exits.
- **A tiny timeout.** `flush(0.1)` returns as soon as the time is up, with
  records still queued, and the job exits as if it had finished.
- **Ignoring the return value.** A job that exits 0 with records still queued
  tells the scheduler everything worked.

## Try it

Make the job deliver all 1000 records before it exits, and exit non-zero if any
are still queued.

### What to look for

No `TERMINATE` warning on stderr, the success line, and 1000 records on the
topic in the run's panel, spread over three partitions.
