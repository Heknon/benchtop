---
title: Session windows
summary: Group each user's clicks into sessions that end after 30 seconds of inactivity, with their start, end and size.
kind: code
stage: options
minutes: 8
concepts: [windowing]
assumes: [Tumbling and hopping windows]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/kstream/SessionWindows.java
kafka:
  topics:
    - name: clicks
      partitions: 1
      config: {retention.ms: -1}
      seed:
        count: 10
        key: "{['u-1', 'u-2', 'u-1', 'u-1', 'u-2', 'u-2', 'u-2', 'u-1', 'u-1', 'u-3'][i]}"
        value: {page: "p-{i}"}
        timestamp: "{1767225600000 + 1000 * [0, 5, 10, 20, 30, 55, 80, 100, 110, 600][i]}"
    - {name: sessions, partitions: 1, config: {retention.ms: -1}}
runtime: {language: java, timeout: 60}
hints:
  - Fixed windows cut u-2's visit at the minute boundary. Which window type has no fixed size?
  - "`SessionWindows` is defined by an inactivity gap. A session's `end()` is the time of its last click."
  - "u-1 is idle for 80 seconds between two bursts of clicks. How many sessions is that with a 30-second gap?"
checks:
  - id: u1-first
    type: records
    title: "u-1's first session: 3 clicks from 00:00:00 to 00:00:20"
    topic: sessions
    where: {user: u-1, start: 1767225600000, end: 1767225620000, clicks: 3}
    count: 1
    fail: "`sessions` has no single record for u-1 with 3 clicks from 1767225600000 to 1767225620000."
    pass: "u-1: 3 clicks from 00:00:00 to 00:00:20."
  - id: u1-second
    type: records
    title: "u-1's second session: 2 clicks from 00:01:40 to 00:01:50"
    topic: sessions
    where: {user: u-1, start: 1767225700000, end: 1767225710000, clicks: 2}
    count: 1
    fail: "`sessions` has no single record for u-1 with 2 clicks from 1767225700000 to 1767225710000."
    pass: "u-1: 2 clicks from 00:01:40 to 00:01:50."
  - id: u2
    type: records
    title: "u-2 has one session of 4 clicks across the minute boundary"
    topic: sessions
    where: {user: u-2}
    count: 1
    fields: {start: 1767225605000, end: 1767225680000, clicks: 4}
    fail: "u-2 does not have exactly one session on `sessions`, with 4 clicks from 1767225605000 to 1767225680000."
    pass: "u-2: one session, 4 clicks from 00:00:05 to 00:01:20."
---

The shop wants to know how long people browse before they buy, so analytics asks for
**sessions**: a user's clicks grouped into visits, where a visit ends when the user
stops clicking for a while. A per-minute window answers a different question. u-2
clicks every 25 seconds from 00:00:05 to 00:01:20, one visit, and a tumbling minute
cuts it in two.

## Windows sized by the data

A **session window** has no fixed size. Streams starts one at a key's first record
and extends it with each record that comes within the **inactivity gap** of the
previous one. A record that comes later starts a new session. A record that falls
between two sessions and is within the gap of both merges them into one.

```text
u-1  x  x   x                    x  x          gap 30 s
     0  10  20 ------ 80 s ----- 100 110
     [ session 1 ]               [ s 2 ]
```

```java
.groupByKey()
.windowedBy(SessionWindows.ofInactivityGapWithNoGrace(Duration.ofSeconds(30)))
.count()
```

Each session's window has `start()`, the first record's timestamp, and `end()`, the
last record's: unlike time windows, the end is inclusive and the window is exactly as
long as the activity. While a session grows, Streams replaces its result: it deletes
the old session (a record with a `null` value for the old window) and writes the
merged one. `suppress(untilWindowCloses(...))`, as in the previous lesson, holds them
back until stream time passes a session's end plus the gap and grace, and then emits
the final session once. The starter already suppresses and filters out the deletions.

`clicks` has one partition, so one stream time. The last click, from `u-3` at 00:10,
moves stream time far enough to close the other users' sessions.

## Common traps

- Fixed windows for visit data. They cut visits at arbitrary boundaries and report two
  half-visits.
- A gap that is too long. A 2-minute gap joins u-1's two bursts into one five-click
  visit with 80 idle seconds in it.
- Reading sessions as they grow. Without `suppress`, a consumer sees each
  intermediate session and the deletions that replace them.

## Try it

Replace the fixed windows with session windows that end after 30 seconds without a
click.

### What to look for

Three sessions on `sessions`: two for u-1 (3 clicks, then 2) and one for u-2 (4 clicks
from 00:00:05 to 00:01:20). u-3's single click at 00:10 stays open and is not
written.
