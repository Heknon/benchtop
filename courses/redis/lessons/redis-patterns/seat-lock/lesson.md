---
title: Holding a seat with a lock
summary: Hold a seat with SET NX PX and an owner token, so one buyer gets it, an abandoned hold frees itself, and a release never removes someone else's hold.
kind: code
minutes: 8
stage: happy
concepts: [distributed-locks]
assumes: [Keys that expire]
sources:
- "target/redis-py/redis/lock.py#Lock"
- "target/redis/src/t_string.c#setGenericCommand"
- "docs/evidence/atomicity.py"
runtime: {timeout: 30, env: {MALLOC_ARENA_MAX: "2"}}  # threads within the memory limit
redis:
  topology: standalone
  events:
  # The second command whose first argument is hold:gig-7:B8 (the first is X's SET) runs at
  # once, but its reply reaches the program 800 ms late.
  - {op: hold, node: redis, cmd: "*", key: "hold:gig-7:B8", skip: 1, ms: 800, count: 1, note: "a reply about hold:gig-7:B8 is held for 800 ms"}
checks:
- id: one-buyer
  type: value
  title: "One of the ten buyers booked A12"
  key: "booked:gig-7:A12"
  length: 1
  hint: "Checking that the hold is free and then setting it are two steps; ten buyers can all pass the check. `SET ... NX` does both at once."
- id: expired
  type: value
  title: "B7: X's late release left Y's hold in place"
  key: "hold:gig-7:B7"
  equals: "~^buyer-y-"
  fail: "`hold:gig-7:B7` doesn't belong to Y at the end of the run."
  hint: "When X releases, its 300 ms hold expired long ago and the key holds Y's token. What does your release delete? And could Y take the seat at all, if X's hold never expired?"
- id: stalled
  type: value
  title: "B8: a release whose reply was delayed didn't remove Y's hold"
  key: "hold:gig-7:B8"
  equals: "~^buyer-y-"
  fail: "`hold:gig-7:B8` doesn't belong to Y at the end of the run."
  hint: "Look at the held command in the Commands tab. If your release reads the token, compares it in Python and then deletes, X's hold can expire and Y's appear between the read and the delete."
- id: abandoned
  type: keys
  title: "Every hold expires by itself, including Z's abandoned hold on C3"
  pattern: "hold:*"
  count: {min: 1}
  ttl: {min: 1, max: 60}
- id: lab
  type: commands
  title: The lab delayed one reply about B8
  cmd: "~."
  held: true
  count: {min: 1}
  pass: "The lab held one reply back, as planned."
  fail: "The lab held fewer replies than planned: your program sent fewer commands than the scene needs."
  hint: This check is about the lab, not your program.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`r.set(key, token, nx=True, px=ttl_ms)` takes the hold only if nobody has it, with a TTL, in one command."
- "A release has to compare the stored token with yours and delete only on a match, as one step: a two-line Lua script run with `r.register_script(...)`."
- "redis-py's `r.lock(name, timeout=...)` does the same (`acquire(token=...)`, `release()`); the checks don't mind which you use, as long as the keys are `hold:<seat>`."
---

A buyer picks seat A12 and has five minutes to pay. While they pay, nobody else may take
the seat. Ten buyers clicking at the same moment must produce one hold, and a buyer who
closes the browser must not keep the seat for ever.

That is a **lock**: a key whose existence means "taken". Redis gives you the three things
a lock needs in a single command:

```text
SET hold:gig-7:A12 buyer-3-9f2c1a7e NX PX 300000
                   ^ owner token    ^  ^ expires by itself after 300 s
                                    only if nobody holds it
```

- **`NX`** makes check-and-take atomic. `GET` followed by `SET` lets several buyers see
  "free" before any of them writes.
- **`PX`** (or `EX`) gives the hold a lifetime. A holder that crashes, loses its network or
  is simply closed releases nothing; the TTL releases the seat for it.
- **The owner token** is a value unique to this attempt (a buyer id plus a random part). It
  is what makes a safe release possible.

### Releasing safely

The TTL is also a trap. A holder that takes longer than the TTL loses the hold without
knowing it, and the seat may already be held by someone else when it finishes:

```text
X: SET hold:B7 x-1 NX PX 300   OK
   ... X is slow (600 ms) ...
   t=300 ms: the hold expires
Y: SET hold:B7 y-1 NX PX 5000  OK
X: DEL hold:B7                  removes Y's hold
```

So a release must delete the key only if it still holds *your* token. Reading the token,
comparing in Python and then deleting isn't enough: between your `GET` and your `DEL`, your
hold can expire and another buyer's appear. The comparison and the delete have to run as
one step on the server, which is what a short Lua script does (Redis runs a script without
interleaving other clients' commands):

```lua
if redis.call('GET', KEYS[1]) == ARGV[1] then
  return redis.call('DEL', KEYS[1])
end
return 0
```

redis-py's `Lock` class (`r.lock(...)`) is built the same way: `SET NX PX` with a random
token to acquire, and a script like this one to release. On this lab, releasing a redis-py
lock after its TTL raised `LockNotOwnedError` and left the new holder's lock alone, while a
plain `DEL` removed it (`docs/evidence/atomicity.out`).

### The task

`main.py` plays four scenes against your `hold_seat` and `release_seat`:

1. ten buyers want A12 at the same instant (each one that gets the hold books the seat),
2. X holds B7 for 300 ms, takes 600 ms, and releases after Y has taken B7,
3. X releases B8 well within its 400 ms, but the lab delays Redis's reply to one command
   about B8 by 800 ms, during which X's hold expires and Y takes the seat,
4. Z holds C3 and never comes back.

Write the two functions so that one buyer books A12, Y still holds B7 and B8 at the end,
and every hold, Z's included, expires by itself. Use the key `hold:<seat>`.

## Common traps

- **No TTL.** An abandoned hold keeps the seat for ever, and a slow holder's hold never
  makes way for the next buyer.
- **`DEL` to release.** Correct only if the hold hasn't expired, which the holder can't
  know.
- **`GET`, compare, `DEL`.** Correct until the hold expires between the read and the
  delete. Scene 3 makes that happen.

## Try it

Run the starter. Then add the TTL, then the token check, and watch scenes 2 and 3.

### What to look for

In the Commands tab, Y's `SET hold:gig-7:B7 ... NX` returns OK only if X's hold has expired.
X's late release then returns 0 (nothing deleted), and in scene 3 the delayed reply is
marked as held. The Keys tab shows three holds at the end, each with a TTL.
