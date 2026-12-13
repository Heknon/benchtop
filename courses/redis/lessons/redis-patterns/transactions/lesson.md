---
title: MULTI/EXEC has no rollback
summary: A transaction whose third command fails still applies the other three. Validate before you queue, so a bad order changes nothing.
kind: code
minutes: 8
stage: failure
concepts: [multi-exec]
assumes: [The counter that lost updates]
sources:
- "target/redis/src/multi.c#execCommand"
- "target/redis/src/multi.c#queueMultiCommand"
- "docs/evidence/atomicity.py"
runtime: {timeout: 20}
redis:
  topology: standalone
  seed:
  - [SET, "stock:gig-7", "100"]
  - [SET, "sold:gig-7", "0"]
  - [SET, "revenue:gig-7", "0"]
checks:
- id: stock
  type: value
  title: "`stock:gig-7` is 80: only the 8 good orders took seats"
  key: "stock:gig-7"
  equals: 80
  hint: "Count what each order did to stock, including the ones that failed or shouldn't have been accepted."
- id: sold
  type: value
  title: "`sold:gig-7` is 20"
  key: "sold:gig-7"
  equals: 20
- id: revenue
  type: value
  title: "`revenue:gig-7` is 98000 cents"
  key: "revenue:gig-7"
  equals: 98000
- id: orders
  type: value
  title: "`orders:gig-7` lists the 8 accepted orders"
  key: "orders:gig-7"
  length: 8
  hint: "An order whose EXEC returned an error still pushed its id: RPUSH was one of the commands that worked."
- id: report
  type: report
  title: "Your report says 8 accepted and 2 rejected"
  json: {accepted: 8, rejected: 2}
- id: atomic
  type: commands
  title: Each accepted order was applied in one atomic step
  cmd: [MULTI, EVALSHA, EVAL, FCALL]
  count: {min: 8}
  hint: "Validating first doesn't replace the transaction: the four commands must still apply together."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read the EXEC rows in the Commands tab. For o8, three of the four commands succeeded."
- "Which orders are wrong? A negative quantity applies cleanly, which is worse than an error. A price of \"4900.0\" fails only when EXEC runs it."
- "Check `qty` is a positive int and `cents` a non-negative int before building the pipeline; return False without sending anything otherwise."
---

A ticket checkout updates four keys at once: decrement `stock:gig-7`, increment `sold:gig-7`, add the price to `revenue:gig-7`, and append the order ID to `orders:gig-7`. Wrapping them in `MULTI`/`EXEC` (`r.pipeline(transaction=True)`) looks like a standard database transaction—if anything fails, everything rolls back, right?

Not in Redis. **Redis `MULTI`/`EXEC` has no rollback.**

### What `MULTI`/`EXEC` actually guarantees (and what it does not)

A Redis transaction gives you two guarantees:

1. **Isolation:** Every command queued between `MULTI` and `EXEC` runs back-to-back with no other client's command interleaved.
2. **All-or-nothing delivery:** If the client disconnects before `EXEC` arrives, Redis discards the entire queue.

What it does *not* do is undo earlier commands when a later command fails at execution time. Redis separates errors into two phases:

- **Queue-time errors** (unknown command name, wrong number of arguments): Redis rejects the command immediately and aborts the entire `EXEC`.
- **Execution-time errors** (calling `INCRBY` with `"4900.0"`, or running a list command on a string key): Redis cannot detect these until `EXEC` runs. The failing command returns an error in its slot of the reply array, and **every other command in the transaction still applies**:

```text
MULTI
DECRBY stock:gig-7 1         -> QUEUED
INCRBY sold:gig-7 1          -> QUEUED
INCRBY revenue:gig-7 4900.0  -> QUEUED (syntax looks valid!)
RPUSH  orders:gig-7 o8       -> QUEUED
EXEC -> 1) 88
        2) 12
        3) ERR value is not an integer or out of range
        4) 8   (stock, sold, and orders STILL changed!)
```

When `p.execute()` raises `redis.ResponseError` in Python, it is already too late—`stock:gig-7`, `sold:gig-7`, and `orders:gig-7` have already been modified while `revenue:gig-7` stayed untouched. Redis intentionally omits rollback because runtime command errors are treated as application bugs, and avoiding an undo log keeps the server fast and simple.

### How to keep state consistent

Because Redis will not roll back a bad command—and will happily execute a syntactically valid but nonsensical command like `DECRBY stock:gig-7 -2` (which *adds* stock!)—your application must guard the boundary:

- **Validate every input before opening the pipeline.** Check types and ranges in Python first (`isinstance(v, int) and not isinstance(v, bool)`, `qty > 0`, `cents >= 0`). If anything is invalid, return `False` without sending a single command to Redis.
- **Keep the transaction for valid orders.** Pre-validation does not replace `MULTI`/`EXEC`; valid orders still need all four updates to execute atomically together.

> [!NOTE]
> What if validity depends on current data *inside* Redis (for example, "is `stock:gig-7 >= qty`?")? `MULTI`/`EXEC` alone cannot branch on values read mid-transaction—that requires `WATCH` optimistic locking (next lesson) or a Lua script.

## Common traps

- **Catching `redis.ResponseError` around `p.execute()` and assuming nothing changed.** Catching the exception keeps the process alive, but three of `o8`'s four writes are already committed in Redis.
- **Only checking for errors, not business invariants.** Order `o5` passes `qty=-2` and `cents=-9800`; Redis executes `DECRBY stock:gig-7 -2` with zero errors, silently inflating stock and shrinking revenue.
- **Forgetting that `bool` is a subclass of `int` in Python.** `isinstance(True, int)` is `True`; check `not isinstance(v, bool)` when validating integer inputs.

## Try it

In `main.py`, ten orders (`o1` through `o10`) are passed to `checkout(order)` with `stock:gig-7` starting at `100`. Two orders are invalid: `o5` has negative `qty` and `cents` (`-2`, `-9800`), and `o8` has a float-formatted string `"4900.0"` for `cents`. Right now, `checkout` queues every order unconditionally into `r.pipeline(transaction=True)`.

Run the starter first and inspect `stock:gig-7`, `sold:gig-7`, `revenue:gig-7`, and `orders:gig-7`. Then update `checkout(order)` (leaving `ORDERS` and the loop below it untouched) so that:

1. Invalid orders (`qty` not a positive integer, or `cents` not a non-negative integer) send no Redis commands and return `False`.
2. Valid orders still apply all four updates in a single atomic `MULTI`/`EXEC` transaction and return `True`.
3. At the end of the run, `stock:gig-7` is `80`, `sold:gig-7` is `20`, `revenue:gig-7` is `98000`, `orders:gig-7` has length `8`, and the report shows `accepted: 8, rejected: 2`.

### What to look for

In the starter run, look at the `EXEC` for `o8` in the Commands tab: slot 3 errors with `ERR value is not an integer or out of range`, yet `orders:gig-7` ends up with 10 entries and `stock:gig-7` is `81` (corrupted by both `o5` and `o8`). After adding pre-validation, `o5` and `o8` never touch Redis, `stock + sold` equals `100`, and `revenue:gig-7` matches `20 × 4900 = 98000`.
