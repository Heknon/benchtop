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

A customer clicks **Buy**, the order service calls Redis, and 500 ms later the request times out. What should the caller do? Retry—because the packet might have been dropped before reaching Redis. The trouble is that a timeout is ambiguous: it looks identical whether the write never arrived *or* succeeded right before the reply stalled in transit. If your service cannot distinguish a retry from a brand-new order, the customer gets charged and booked twice:

```text
Caller             Order service         Redis
place(req-008) ──▶ XADD orders ... ────▶ appended (entry 1)
                   ... reply stalls 1.5 s ...
     timeout ◀──── TimeoutError (0.5 s)
place(req-008) ──▶ XADD orders ... ────▶ appended AGAIN!
```

Disabling retries is not an answer—now a dropped reply looks like a failed purchase even though the order went through. Instead, make the receiving endpoint **idempotent**: executing the same logical request twice produces the exact same side effect and return value as executing it once.

Non-idempotent operations (`XADD` to a stream, charging a card, decrementing inventory) become idempotent when the caller generates an **idempotency key** (`request_id`) once per logical order and reuses it on every retry. The server remembers each `request_id` it has processed alongside the result it produced.

### Why two round trips still break—in either order

Checking or recording the `request_id` in a separate round trip from `XADD` opens a failure window that a timeout can fall right into:

| Order of two round trips | What happens if a stall hits between step 1 and step 2 | Outcome |
|---|---|---|
| 1. `XADD orders`, then 2. `SET request:<id>` | The order is in `orders`, but `request:<id>` was never saved | The retry appends a **duplicate order** |
| 1. `SET request:<id> NX`, then 2. `XADD orders` | `request:<id>` is saved, but `XADD` never ran | The retry sees the marker and **skips placing the order** |

The check, the append, and saving the idempotency record must execute as **one atomic step on Redis**. A short Lua script does all three without interleaving any other command, and returns the original stream entry ID when a retry arrives:

```lua
local existing = redis.call('GET', KEYS[1])       -- request:<id>
if existing then
  return existing                                 -- retry: return original id
end
local id = redis.call('XADD', KEYS[2], '*', 'request', ARGV[1], 'seat', ARGV[2], 'buyer', ARGV[3])
redis.call('SET', KEYS[1], id, 'EX', 86400)
return id
```

In `redis-py`, register the script once and call it with `keys=[f"request:{request_id}", "orders"]`:

```python
place = r.register_script(LUA_PLACE)
order_id = place(keys=[f"request:{request_id}", "orders"],
                 args=[request_id, seat, buyer])
```

Give `request:<id>` a TTL long enough to outlive any realistic retry window (minutes for synchronous HTTP retries, up to 24 hours for background queues), but never store it without a TTL—one permanent key per order will eventually fill memory.

> [!NOTE]
> A `MULTI`/`EXEC` transaction cannot replace Lua here because `MULTI`/`EXEC` has no conditional branching: it cannot read `GET request:<id>` and decide whether to skip `XADD` inside the same atomic step.

## Common traps

- **Mark first (`SET NX`), then `XADD`.** If a timeout or crash hits after `SET NX`, every retry thinks the order already exists and the customer's order is silently lost.
- **`XADD` first, then `SET`.** If a timeout hits after `XADD`, the retry finds no marker and places a duplicate order.
- **Omitting the TTL on `request:<id>`.** Idempotency keys are only needed while retries can still arrive; without a TTL they accumulate indefinitely.

## Try it

In `main.py`, the client uses `socket_timeout=0.5` and places 20 orders (`req-000` through `req-019`), retrying each up to 3 times on `TimeoutError` or `ConnectionError`. The lab delays two Redis replies by 1.5 s so two requests time out *after* Redis executes them. Right now, `place_order` simply calls `r.xadd("orders", ...)`, so each timed-out request gets appended twice.

Run the starter first to see `orders` end up with more than 20 entries. Then update `place_order(request_id, seat, buyer)` (leaving the traffic harness untouched) using a Lua script so that:

1. `orders` contains exactly 20 entries—one per `request_id`.
2. Each `request_id` is stored under `request:<id>` with a TTL (between 60 s and 7 days, e.g., `86400`).
3. Every retry returns the original order ID and all 20 callers get a confirmation (`placed: 20`).

### What to look for

In the starter run, find the two held commands in the Commands tab: each is an `XADD`, followed moments later by a duplicate `XADD` for the same `request_id`, leaving 22 entries in `orders`. After your fix, the retry runs your Lua script again, hits `existing`, and returns the first attempt's entry ID without calling `XADD`; `orders` has exactly 20 entries and the Keys tab shows 20 `request:*` keys with active TTLs.
