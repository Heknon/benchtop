---
title: Entries nobody finishes
summary: A worker died holding 20 orders, and one order fails every time. Claim idle entries with XAUTOCLAIM and set poison entries aside after a few deliveries.
kind: code
minutes: 9
stage: failure
concepts: [consumer-groups]
assumes: [Consumer groups and acknowledgements]
sources:
- "target/redis/src/t_stream.c#xautoclaimCommand"
- "target/redis/src/t_stream.c#xpendingCommand"
- "docs/evidence/streams_pubsub.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  # 50 orders; worker-1 read the first 20 and died before acknowledging any of them.
  - {gen: stream, key: orders, count: 50, fields: {order_id: "order-{i}", amount: "35"}, group: mailer, read: 20, consumer: worker-1}
checks:
- id: pending
  type: stream
  title: "Group `mailer` has nothing pending at the end"
  key: orders
  group: mailer
  pending: 0
  hint: "`>` only ever returns entries never delivered to anyone. Who will deliver worker-1's again?"
- id: claimed
  type: commands
  title: The worker claimed idle entries
  cmd: [XAUTOCLAIM, XCLAIM]
  args: [orders, mailer]
  err: none
  count: {min: 1}
- id: sent
  type: value
  title: All 49 deliverable orders got their email, once each
  key: "mailer:sends"
  equals: 49
- id: dead
  type: stream
  title: "The order that always fails was moved to `orders:dead`"
  key: "orders:dead"
  length: 1
  hint: An entry that fails on every attempt would otherwise be claimed and retried for ever.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read its last line: how many entries are still pending, and which consumer holds them (XPENDING in the stream check)?"
- "`r.xautoclaim(stream, group, me, min_idle_time=ms, start_id='0-0', count=50)` returns a next cursor, the claimed entries and deleted ids; loop until the cursor is `0-0`."
- "Each delivery, claims included, adds one to an entry's delivery count; `r.xpending_range(stream, group, '-', '+', n, consumername=me)` shows it as `times_delivered`."
---

Suppose `worker-1` pulls a batch of 20 orders from the `mailer` consumer group and is killed before sending any of them. A replacement pod, `worker-2`, starts up and reads with `">"`. It happily processes every *new* order that arrives—while `worker-1`'s 20 orders sit stranded in the Pending Entries List (PEL) forever, owned by a consumer that will never return.

A second failure mode hides right beside it: an order with a malformed email address raises `BadAddress` on every attempt. Because `handle()` does not call `XACK` on failure, that entry stays in the PEL. If a recovery loop blindly reclaims and retries it forever, it becomes a **poison entry** that burns CPU and clogs the PEL indefinitely.

### Reclaiming stranded entries with `XAUTOCLAIM`

Every entry in the PEL tracks three pieces of metadata: its current **owner**, its **idle time** in milliseconds (time elapsed since its last delivery or claim), and its **delivery count** (`times_delivered`).

When an entry has been idle far longer than normal processing takes, its owner is almost certainly dead or wedged. **`XAUTOCLAIM`** scans the PEL from a cursor, finds entries idle for at least `min_idle_time` milliseconds (regardless of who owns them), transfers ownership to the calling consumer, resets their idle timer to `0`, and increments their delivery count by `1`:

```text
PEL (group: mailer)
  1765500000123-0  worker-1  idle: 1200ms  deliveries: 1
                     |
  XAUTOCLAIM (min_idle=500ms) -> transfers to worker-2
                     v
  1765500000123-0  worker-2  idle:    0ms  deliveries: 2
```

In `redis-py`, `xautoclaim` returns a 3-tuple: `(next_cursor, claimed_entries, deleted_ids)`. Keep calling it with `start_id=next_cursor` until `next_cursor == "0-0"`, which signals a complete pass over the PEL:

```python
cursor = "0-0"
while True:
    cursor, claimed, _deleted = r.xautoclaim(
        "orders", "mailer", "worker-2",
        min_idle_time=500, start_id=cursor, count=50,
    )
    for entry_id, fields in claimed:
        ...
    if cursor == "0-0":
        break
```

(`XCLAIM` does the same ownership transfer if you already have specific entry IDs from `XPENDING`, whereas `XAUTOCLAIM` combines the scan and the claim in one round trip.)

Choose `min_idle_time` generously above your slowest legitimate processing time. If an email call can take 2 seconds and you set `min_idle_time=500`, a live worker's in-flight entry gets stolen and sent twice.

### Detecting and dead-lettering poison entries

Because every initial delivery *and* every `XAUTOCLAIM` increments an entry's delivery count, you can spot poison entries by inspecting `XPENDING` (`xpending_range`):

```python
rows = r.xpending_range("orders", "mailer", "-", "+", 1000, consumername="worker-2")
# Each row is a dict: {"message_id": "...", "consumer": "worker-2",
#                      "time_since_delivered": 12, "times_delivered": 3}
```

Once an entry's `times_delivered` reaches your retry limit (`MAX_DELIVERIES`), stop retrying it:

1. Copy the entry's fields (plus useful context like `original_id` and `deliveries`) into a **dead-letter stream** (`orders:dead`) so an engineer or separate repair job can inspect it later.
2. Call `r.xack(STREAM, GROUP, entry_id)` so it leaves the PEL and stops blocking recovery.

## Common traps

- **Reading only `">"` in workers.** New workers never see entries owned by a dead consumer; without periodic `XAUTOCLAIM`, stranded orders stay pending forever.
- **Setting `min_idle_time` to `0` (or too low).** Healthy workers still in the middle of processing an entry have their work stolen and duplicated.
- **Forgetting to `XACK` after writing to the dead-letter stream.** Copying a poison entry to `orders:dead` without acknowledging it leaves it in the PEL to be claimed and dead-lettered again on every cycle.

## Try it

Before your code runs, `orders` holds 50 orders, and `worker-1` has already read the first 20 and vanished without acknowledging them. One of the 50 orders triggers `BadAddress` every time `mailer.send` runs.

Right now, `main.py` runs as `worker-2`, reads only `">"`, and breaks as soon as `new` is empty—leaving 21 entries pending. Update `main.py` so that it:

1. Claims any entries pending longer than `CLAIM_IDLE_MS` with `r.xautoclaim` (looping until the returned cursor is `"0-0"`).
2. Checks delivery counts with `r.xpending_range` and, once an entry has been delivered at least `MAX_DELIVERIES` times, appends it to `DEAD` (`"orders:dead"`) and acknowledges it with `r.xack`.
3. Handles all other claimed entries normally with `handle(entry_id, fields)`.
4. Keeps looping until both `new` is empty *and* `pending_count() == 0`.

### What to look for

Run the starter first to see `29 emails sent, 21 entries still pending`. After your fix, the output reports `49 emails sent, 0 entries still pending`, `orders:dead` holds the 1 undeliverable order, and the Commands tab shows `XAUTOCLAIM` reclaiming `worker-1`'s stranded batch.

