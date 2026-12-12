---
title: Orders that are placed once
summary: A caller retries an order after a timeout, but the first attempt went through. Key each order by its request id so a retry returns the first order instead of placing another.
kind: code
minutes: 9
stage: failure
concepts: [idempotency]
assumes: [The counter that lost updates]
sources:
- "target/redis-py/redis/retry.py#Retry"
- "target/redis/src/t_stream.c#xaddCommand"
- "docs/evidence/client_patterns.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  events:
  # Two of the program's commands run at once, but their replies arrive 1.5 s late, longer
  # than the service's 0.5 s timeout: a stall right after Redis did the work.
  - {op: hold, node: redis, cmd: "*", skip: 8, ms: 1500, count: 1, note: "the reply to the 9th command is held for 1.5 s"}
  - {op: hold, node: redis, cmd: "*", skip: 14, ms: 1500, count: 1, note: "the reply to the 16th command is held for 1.5 s"}
checks:
- id: lab
  type: commands
  title: The lab stalled two of Redis's replies past the timeout
  cmd: "~."
  held: true
  count: {min: 2}
  pass: "The lab held 2 replies back, as planned."
  fail: "The lab held fewer replies than planned: your program sent fewer commands than the scene needs."
  hint: This check is about the lab, not your program.
- id: once
  type: stream
  title: "20 requests, 20 orders in `orders`"
  key: orders
  length: 20
  fail: "`orders` doesn't hold exactly one order per request id."
  hint: "Find the held reply in the Commands tab and read what the same request did next. More than 20: a retry placed the order again. Fewer: a retry was told \"already placed\" for an order that never was."
- id: remembered
  type: keys
  title: "Each request id is remembered under `request:<id>`, with a TTL"
  pattern: "request:*"
  count: 20
  ttl: {min: 60, max: 604800}
  hint: "Request ids are kept long enough to catch any retry (minutes to a day), not for ever."
- id: confirmed
  type: report
  title: Every caller got a confirmation (20 placed)
  json: {placed: 20}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The caller sends the same `request_id` on every retry. Use it to recognise a request you have already handled."
- "Recording the id and appending the order must happen together: if the stall hits between two round trips, either a retry places the order again, or the order is never placed."
- "A short Lua script: GET `request:<id>`; if it exists return it, else XADD the order, SET `request:<id>` to the new entry id with a TTL, and return the id."
---

A caller places an order, waits 0.5 s, gets a timeout and tries again. Retrying is the
right thing for the caller to do: a timeout might mean the order never arrived. It might
also mean the order was placed and the reply was lost. If the service can't tell the
second attempt from a new order, the customer gets two.

```text
caller                  order service                  Redis
place(req-008) ───────▶ XADD orders ... ─────────────▶ appended (1-8)
                        ...reply stalls 1.5 s...
       timeout ◀─────── TimeoutError
place(req-008) ───────▶ XADD orders ... ─────────────▶ appended again
```

Turning retries off doesn't fix it: the caller then reports an error for an order that
exists. The fix is on the receiving side. An operation is **idempotent** when doing it twice
has the same effect as doing it once. A write that isn't idempotent by nature (append an
order, charge a card, add to a counter) becomes idempotent with an **idempotency key**: an
id the caller chooses once per logical request and sends with every retry. The service
remembers which ids it has handled and what it answered.

### Recording the key without opening a new window

The order and the record of its request id must be written as one step. Two round trips
leave a gap a stall can fall into, and each order of the two fails differently:

| Steps | Stall hits after step 1 | Result |
|---|---|---|
| `XADD` the order, then `SET request:<id>` | the order exists, the id doesn't | the retry places it again |
| `SET request:<id> NX`, then `XADD` | the id exists, the order doesn't | the retry is told "already placed"; no order |

A Lua script runs both on the server with nothing in between, and can return the earlier
answer to a retry:

```lua
local existing = redis.call('GET', KEYS[1])          -- request:<id>
if existing then return existing end                  -- a retry: same answer
local id = redis.call('XADD', KEYS[2], '*', ...)      -- orders
redis.call('SET', KEYS[1], id, 'EX', 86400)
return id
```

The key needs a TTL longer than any retry can arrive (minutes for a client, a day for a
queue that redelivers), and no longer: one key per request adds up. A retry that arrives
while the first attempt is still running is a separate problem; the script handles it
because Redis runs one script at a time.

### The task

`main.py` places 20 orders, `req-000` to `req-019`, and retries each one up to three times
after a timeout. The service's Redis client times out after 0.5 s, and the lab delays two of
Redis's replies by 1.5 s. Change `place_order` so that:

- `orders` ends with exactly 20 entries, one per request id,
- each request id is recorded under `request:<id>` with a TTL,
- every request is confirmed (`placed` is 20).

## Common traps

- **Mark, then write.** `SET request:<id> NX` succeeds, the stall hits, and the retry finds
  the mark and skips an order that was never written.
- **Write, then mark.** The order is written, the stall hits before the mark, and the retry
  writes it again.
- **A transaction.** `MULTI` runs both commands, but it can't skip the XADD when the id
  already exists.

## Try it

Run the starter and count the entries in `orders` in the Keys tab. Find the held replies in
the Commands tab and follow each request id.

### What to look for

With the starter, the held command is an `XADD`, and the same request's retry is a second
`XADD`. With the fix, the retry runs your script again and returns the entry id of the first
attempt; `orders` holds 20 entries and there are 20 `request:*` keys.
