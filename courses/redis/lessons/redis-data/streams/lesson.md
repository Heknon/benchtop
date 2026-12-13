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

When a customer places an order, several services care about it: the mailer sends a receipt, analytics updates revenue charts, and fraud detection scores the transaction. Each service needs every order in arrival order—and if analytics pauses for a few seconds during a GC pause or deploy, it must be able to catch up.

A Redis list cannot do this: popping an entry destroys it for everyone else. Pub/sub cannot do it either: anything published while a subscriber is disconnected is dropped forever.

A Redis **stream** is an append-only log built for this exact workload. Every entry gets a strictly increasing ID assigned by Redis—`<milliseconds>-<sequence>` (for example `1765500000123-0`, then `1765500000123-1` if another entry arrives in the same millisecond)—along with a flat map of field-value pairs. Reading a stream never removes entries; each reader tracks its own cursor (the last ID it saw) and asks Redis for everything strictly after that ID.

```text
orders (append-only log, IDs = <ms>-<seq>)
  1765500000123-0  order_id=order-0  seat=A0  amount=35
  1765500000124-0  order_id=order-1  seat=A1  amount=35
  1765500000124-1  order_id=order-2  seat=A2  amount=35
```

| Command | redis-py | What it does |
|---|---|---|
| `XADD orders * f v ...` | `r.xadd("orders", {...})` | Append an entry (`*` lets Redis generate the ID) |
| `XADD orders MAXLEN ~ 1000 * ...` | `r.xadd("orders", {...}, maxlen=1000, approximate=True)` | Append and cap length at roughly 1,000 entries |
| `XRANGE orders - +` | `r.xrange("orders")` | Read entries in a range (`XREVRANGE` reads newest first) |
| `XREAD COUNT 500 BLOCK 200 STREAMS orders <id>` | `r.xread({"orders": id}, count=500, block=200)` | Return entries after `<id>`, waiting up to 200 ms |
| `XLEN orders` | `r.xlen("orders")` | Current number of entries in the stream |

### Bounding stream memory with approximate trimming

Because reading never deletes entries, an uncapped stream grows until Redis runs out of memory. You cap it by trimming old entries from the head of the log—either by count (`MAXLEN 1000`) or by age (`MINID <id>`, since IDs begin with a Unix millisecond timestamp).

Under the hood, Redis stores stream entries in compressed macro-nodes (listpacks of roughly 100 entries each) inside a radix tree. Exact trimming (`MAXLEN 1000`, `approximate=False`) forces Redis to unpack and edit a macro-node on every single append. **Approximate trimming** (`MAXLEN ~ 1000`, `approximate=True`) only drops whole macro-nodes once they fall past the cap. The stream may temporarily hold 1,000 to 1,100 entries instead of exactly 1,000, in exchange for O(1) amortized trimming on every `XADD`.

Pass the cap directly to `XADD` rather than running a periodic `XTRIM` job—otherwise a traffic burst between trim runs can blow past your memory budget.

### Why `$` silently drops entries in a loop

A common mistake when tailing a stream is passing `"$"` on every `XREAD` call. `"$"` does **not** mean "continue from where I left off"—it means "only entries added *after this specific `XREAD` call starts*". Look at what happens between two calls:

```text
t=0  XREAD ... $        -> blocks, receives order-0 (id=10-0)
t=1  reader handles order-0 in Python
t=2  producer appends order-1 (11-0) and order-2 (12-0)
t=3  XREAD ... $        -> waits AFTER 12-0! order-1,2 GONE
     XREAD ... 10-0     -> immediately gets order-1, order-2
```

Every time your reader is busy processing a batch—or even between a `block=200` timeout and the next loop iteration—any entries written in that gap are silently skipped if you pass `"$"`.

Instead, pin a real ID once when the reader starts, then advance it to the last entry ID you received:

```python
newest = r.xrevrange("orders", count=1)
last_id = newest[0][0] if newest else "0-0"

reply = r.xread({"orders": last_id}, block=200, count=500)
# reply looks like: [("orders", [("1765500000123-0", {"order_id": "order-0", ...}), ...])]
```

Updating `last_id = entry_id` as you process each entry guarantees that the next `XREAD` picks up immediately after the last entry you saw, with zero gaps.

## Common traps

- **Passing `"$"` inside a `while True` loop.** Any entry appended while your code processes a batch or after a timeout returns is skipped silently. Resolve the starting position once (using `xrevrange` or `"0-0"`), then track `last_id`.
- **Omitting `maxlen` on `XADD`.** Streams never auto-delete read entries. Without `maxlen` or `minid`, the stream quietly grows until it crowds out everything else in Redis.
- **Falling behind the trim cap.** If a reader pauses long enough for unread entries to be trimmed away by `MAXLEN`, those entries are gone permanently—size your cap for the longest consumer lag you need to tolerate.

## Try it

`main.py` starts a reader thread (`follow`) and then appends 1,500 orders (`order-0` through `order-1499`) from `produce`. Right now, `produce` appends without a cap and `follow` passes `"$"` on every `r.xread` call, missing a large chunk of the orders.

Update `main.py` so that:

1. Every `r.xadd("orders", ...)` in `produce()` caps the stream at roughly 1,000 entries using `maxlen=1000, approximate=True`.
2. `follow()` determines its starting cursor once (using `r.xrevrange("orders", count=1)` or `"0-0"` if empty) and advances `last_id` to each received `entry_id`, passing `last_id` to `r.xread`.

### What to look for

Run the starter first to see how many orders `$` silently drops while `orders` balloons to 1,500 entries. After your fix, the final JSON report shows `{"received": 1500, "last_order": "order-1499"}`, and the Keys tab shows `orders` capped at roughly 1,000 entries (between 1,000 and 1,200).

