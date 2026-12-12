---
title: Many small objects
summary: Write a day of tiny events as 24 hourly batch objects instead of 6,000 one-event objects.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#PutObject"
concepts: [small-objects, cost-model]
assumes: [Your first object]
runtime: {timeout: 90, env: {MALLOC_ARENA_MAX: "2"}}
s3:
  buckets:
  - name: data
checks:
- id: batches
  type: objects
  title: "`events/` holds one object per hour: 24"
  prefix: events/
  count: 24
  pass: 24 hourly objects under `events/`.
  hint: One object per hour of the day.
- id: lines
  type: objects
  title: Each hourly object holds its 250 events, one per line
  prefix: events/
  where: {body_lines: 250}
  all: true
  pass: 250 events in each hourly object, 6,000 in all.
  hint: One event per line; an hour of this day has 250 events.
- id: right-hour
  type: objects
  title: Each event lands in the object for its hour
  keys: [events/2026-12-11/13.jsonl]
  where: {body_contains: '"evt-03300"'}
  hint: "`evt-03300` has the timestamp 2026-12-11T13:12:00; the object for hour 13 should hold it."
- id: puts
  type: requests
  title: The day is written with at most 30 PUT requests
  op: PutObject
  count: {max: 30}
  label: PutObject
  hint: Every event written on its own is a request of its own. Group them before you write.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- The hour is characters 11 and 12 of the ISO timestamp (`e["ts"][11:13]`). Group the events by it in a dictionary.
- "JSON Lines: `\"\\n\".join(json.dumps(e) for e in batch)` and a trailing newline. Each line parses on its own."
- One `put_object` per hour, at `events/2026-12-11/<HH>.jsonl`, then read the 24 objects back to count the lines.
---

A web shop sends its click events to the object store: a timestamp, a user,
a page, about 150 bytes each. The first version writes every event as its own
object. It works, and the bill and the dashboards say otherwise:

- **Requests are the cost.** Every PUT and GET is a request, whatever its
  size. AWS S3 bills PUTs per thousand and GETs per ten thousand; a gateway
  you run yourself pays in CPU, index updates and latency instead. 6,000
  events a day as 6,000 objects is 6,000 PUTs to write them and 6,000 GETs to
  read the day back. Batched by hour, it is 24 of each.
- **Latency dominates.** A request has a fixed cost (connection, signature,
  index update, a round trip) of a few milliseconds. For a 150-byte object
  that fixed cost is nearly all of the time, so throughput is bounded by
  requests per second, not bytes per second.
- **Storage has a floor.** Stores keep metadata and an index entry per
  object, and some round small objects up: AWS bills objects in its
  infrequent-access classes as at least 128 KiB, and disks and erasure-coded pools
  allocate space in fixed-size units. A billion tiny objects is a large index, whatever
  the bytes add up to.

### Batch at write time

Collect events in memory (or on local disk) and write them as one object per
time window, in a format a reader can stream: **JSON Lines** (one JSON
document per line) or CSV, compressed with gzip if they are large, or a
columnar format such as Parquet for analytics.

```text
events/2026-12-11/00.jsonl   250 lines
events/2026-12-11/01.jsonl   250 lines
...
events/2026-12-11/23.jsonl   250 lines
```

The window is a trade: a longer window means fewer, larger objects, and
events that wait longer before they are durable. An hour suits a daily
report; a stream processor might flush every minute or every few megabytes,
whichever comes first. Objects of a few MiB to a few hundred MiB are where
object stores are at their best.

### The task

The starter writes each event to its own object, 16 at a time. Change it to
write one object per hour at `events/2026-12-11/<HH>.jsonl` (`00` to `23`),
with one event per line as JSON, then read the 24 objects back and print how
many events they hold.

Compare the request counts of the two runs in the request list: the starter
makes 6,000 PUTs; your version should make 24 PUTs and 24 GETs.
