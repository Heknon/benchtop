---
title: Orders as a stream
summary: Append orders to a stream with a length cap, and follow new entries from where you left off without missing any.
kind: code
minutes: 8
stage: happy
concepts: [streams]
assumes: [Your first keys]
sources:
- "target/redis/src/t_stream.c#xaddCommand"
- "target/redis/src/t_stream.c#xtrimCommand"
- "target/redis/src/t_stream.c#xreadCommand"
- "docs/evidence/streams_pubsub.py"
runtime: {timeout: 40}
redis:
  topology: standalone
checks:
- id: capped
  type: stream
  title: "`orders` keeps about the last 1000 orders"
  key: orders
  length: {min: 1000, max: 1200}
  hint: Without a cap, a stream keeps every entry until memory runs out.
- id: maxlen
  type: commands
  title: Every order was appended with a cap on the stream
  cmd: XADD
  args: "(?i)^orders (MAXLEN|MINID) "
  count: {min: 1500}
  fail: "Not every XADD to `orders` carried its own MAXLEN or MINID cap."
  hint: "XADD can trim in the same command: a separate XTRIM now and then lets the stream overshoot in between."
- id: xread
  type: commands
  title: The reader followed the stream with XREAD
  cmd: [XREAD, XREADGROUP]
  count: {min: 1}
- id: received
  type: report
  title: The reader saw every one of the 1500 orders
  json: {received: 1500, last_order: order-1499}
  hint: "`$` means \"entries added after this call\". What happens to an order added between two calls?"
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and compare `received` with 1500: the producer finished, so where did the rest go?"
- "`r.xadd('orders', fields, maxlen=1000, approximate=True)` trims as it appends."
- "XREAD returns entry ids. Pass the last id you received to the next call instead of `$`, and start from a real id too: `r.xrevrange('orders', count=1)` gives the newest entry, if any."
---

Orders need to reach several consumers (the mailer, analytics, the fraud check), in
order, and a consumer that was busy for a second must be able to catch up. A list loses
an entry once someone pops it; pub/sub loses anything published while nobody listens.

A **stream** is an append-only log. Each entry has an **id** assigned by Redis,
`<milliseconds>-<sequence>` (`1765500000123-0`), always increasing, and a few
field-value pairs. Reading never removes anything: each reader keeps track of the last id
it has seen and asks for what comes after it.

```text
orders  1765500000123-0  order_id order-0  seat A0  amount 35
        1765500000124-0  order_id order-1  seat A1  amount 35
        ...                                   reader: "after 1765500000124-0?"
```

| Command | redis-py | What it does |
|---|---|---|
| `XADD orders * f v ...` | `r.xadd("orders", {...})` | append; `*` = let Redis pick the id |
| `XADD orders MAXLEN ~ 1000 * ...` | `maxlen=1000, approximate=True` | append and trim to about 1000 |
| `XRANGE orders - +` | `r.xrange("orders")` | read a range of ids |
| `XREAD BLOCK 200 STREAMS orders <id>` | `r.xread({"orders": id}, block=200)` | entries after `<id>`, waiting up to 200 ms |
| `XLEN orders` | `r.xlen("orders")` | number of entries |

### Keeping it bounded

A stream keeps every entry until it is trimmed. `MAXLEN 1000` keeps the last 1000;
`MINID <id>` drops everything older than an id (a time, since ids start with
milliseconds). With `~`, Redis trims only whole internal blocks (of 100 entries by
default), so the stream may hold a few more than asked; that is much cheaper than trimming
exactly on every append. Trim in the XADD itself, so the stream can't overshoot between
two jobs.

### Following new entries

`XREAD ... STREAMS orders $` waits for entries added **after this call**. Every call
means "after whatever is newest right now", so an entry appended while your code was
handling the previous batch, or between a call that timed out and the next one, arrives
between two calls and neither sees it. Pin the position instead: start after the newest
entry that exists when the reader starts (`XREVRANGE orders + - COUNT 1`, or `0-0` if
the stream doesn't exist yet), then always ask for entries after the last id you
received.

## Common traps

- **`$` in every call**, including after a call that timed out. Entries added between
  calls are skipped, silently.
- **No cap.** The stream is the biggest key in Redis a month later.
- **Reading from `0` after trimming.** Entries trimmed away are gone; a reader that falls
  further behind than the cap loses them.

## Try it

`main.py` appends 1500 orders while a reader thread follows the stream. Change it so
that the stream keeps about the last 1000 orders, trimmed by each XADD, and the reader
receives all 1500, ending with `order-1499`.

### What to look for

The starter's reader misses a share of the orders and the stream holds all 1500. Yours
reports 1500 received and the Keys tab shows `orders` with about 1000 entries.
