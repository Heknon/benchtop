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

A checkout changes four keys: stock goes down, sold goes up, revenue goes up, and the order
is listed. They must change together. **MULTI/EXEC** looks like the tool for it:

```python
p = r.pipeline(transaction=True)      # sends MULTI ... EXEC
p.decrby("stock:gig-7", 2)
p.incrby("sold:gig-7", 2)
p.incrby("revenue:gig-7", 9800)
p.rpush("orders:gig-7", "o1")
p.execute()
```

A transaction gives you two guarantees. The queued commands run one after another with no
other client's command in between (**isolation**), and either all of them run or, if the
connection drops before `EXEC`, none do. It does **not** undo anything. Redis checks each
command when it is queued only for things like an unknown command name or a wrong number
of arguments; those abort the whole transaction. A command that fails *while running*
(`INCRBY` on a value that isn't an integer, an operation against a key of the wrong type)
returns an error in its slot of the EXEC reply, and every other command keeps its effect:

```text
MULTI
DECRBY stock:gig-7 1           QUEUED
INCRBY sold:gig-7 1            QUEUED
INCRBY revenue:gig-7 4900.0    QUEUED     (looks fine when queued)
RPUSH orders:gig-7 o8          QUEUED
EXEC  -> 1) (integer) 88
         2) (integer) 12
         3) ERR value is not an integer or out of range
         4) (integer) 8
```

Stock and sold changed, revenue didn't, and the order is listed. On this lab, a DECR in the
same EXEC as a failing INCR stayed applied (`docs/evidence/atomicity.out`). redis-py raises
the error from `execute()`, after EXEC, when the damage is done. Redis's position is that
such errors are programming mistakes that should be caught before production; there is no
rollback to catch them later.

### What to do instead

- **Validate before you queue.** Anything that could fail at run time (types, ranges, a
  value that came from a form or another service) is checked in your code first. A bad
  input never reaches `MULTI`.
- **Values that are wrong but valid** (a negative quantity) don't fail at all. Only your
  validation stops them.
- **When the check needs data in Redis** (is there enough stock?), read it and decide in
  one atomic step: `WATCH` (next lesson) or a Lua script.

### The task

`main.py` runs ten orders through `checkout`. Two are bad: o5 has a negative quantity, and
o8's price is the string `"4900.0"`. Change `checkout` so that a bad order changes nothing
and returns False, and the good ones are still applied in one transaction each. Stock starts
at 100.

## Common traps

- **Catching the error after `execute()`.** The program survives, the data doesn't: three of
  o8's four commands are applied.
- **Accepting negative quantities.** No error anywhere, and stock goes up.
- **Dropping the transaction.** Four separate commands can be interleaved with another
  checkout's, and a crash between them leaves a half-applied order.

## Try it

Run the starter and compare stock, sold and the order list in the Keys tab with the ten
orders. Then add the validation.

### What to look for

With the starter, the EXEC for o8 shows an error but stock is 81 and the list has ten ids.
With validation, o5 and o8 send no commands at all, and stock plus sold is 100.
