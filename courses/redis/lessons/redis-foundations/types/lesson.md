---
title: One key, two types
summary: Two services write the same key as different types and one of them gets WRONGTYPE. Fix it, and name keys so it can't happen again.
kind: code
minutes: 8
stage: failure
concepts: [data-types-choice, wrongtype, key-naming]
assumes: [Your first keys]
sources:
- "target/redis/src/db.c#typeCommand"
- "target/redis/src/t_string.c#incrbyCommand"
- "docs/evidence/basics.py"
runtime: {timeout: 20}
redis:
  topology: standalone
  seed:
  - [HSET, "user:101", name, Ana, email, ana@gigtix.pt, plan, pro]
  - [HSET, "user:102", name, Ben, email, ben@gigtix.pt, plan, free]
  - [HSET, "user:103", name, Chloe, email, chloe@gigtix.pt, plan, free]
  - [HSET, "user:104", name, Dev, email, dev@gigtix.pt, plan, pro]
  - [HSET, "user:105", name, Eli, email, eli@gigtix.pt, plan, free]
checks:
- id: wrongtype
  type: commands
  title: No command got a WRONGTYPE error
  err: WRONGTYPE
  count: {max: 0}
  fail: Some commands were refused with WRONGTYPE.
  hint: The Commands tab shows which command, on which key. What does TYPE say that key is?
- id: profiles
  type: keys
  title: "The five profiles are still hashes"
  pattern: "user:1??"
  count: 5
  key_type: hash
- id: profile-data
  type: value
  title: "Ana's profile still has her email"
  key: "user:101"
  field: email
  equals: ana@gigtix.pt
- id: recent
  type: keys
  title: "Recently viewed events are lists"
  pattern: "recent:*"
  count: 5
  key_type: list
- id: login
  type: commands
  title: Logins are still recorded
  cmd: [SET, HSET, HSETEX, ZADD]
  args: "10[1-5]"
  err: none
  count: {min: 5}
  hint: Keep the login time; store it where it does not replace anything.
- id: report
  type: report
  title: Every home page was built
  json: {pages: 5, errors: 0}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and look at the Keys tab: what type is `user:101` after the run? And at the Commands tab: which command failed?"
- "SET never fails because of the type: it replaces whatever the key held. The command that fails is the next one that expects the old type."
- "Give each kind of data its own key, named after the object it belongs to, or put the login time inside the profile hash."
---

Three services share one Redis server. The accounts team stores each user's profile as
a hash at `user:101` (`name`, `email`, `plan`). Later, another team adds a login
tracker that writes the latest login timestamp with `SET user:101 1765500000`. Their
deploy looks completely healthy — until the accounts service starts throwing errors on
every page load and every profile vanishes.

### Why `WRONGTYPE` shows up in the wrong service

Redis has a single flat keyspace with no tables or schemas. Every key holds one
**type** — `string`, `hash`, `list`, `set`, `zset`, or `stream` — determined by the
command that created it (`SET` creates a string, `HSET` a hash, `LPUSH` a list, `SADD`
a set). Type-specific commands refuse to run on a mismatched key:

```text
WRONGTYPE Operation against a key holding the wrong kind of value
```

The trap is that **`SET` does not care what type the key used to be**. Running `SET` on
an existing hash silently deletes the hash and replaces it with a string:

```text
  accounts: HSET user:101 name Ana ... -> hash (ok)
  login:    SET  user:101 1765500000   -> string (hash wiped!)
  accounts: HGETALL user:101           -> WRONGTYPE error!
```

The writer that caused the collision never sees an error; the next reader expecting the
original type takes the crash. The same error also happens when a reader simply uses
the wrong command for a key's type — for example, calling `SMEMBERS` (a set command) on
a key created with `LPUSH` (a list).

### Inspecting types and using matching commands

You can check what a key actually holds with `r.type(key)`, which returns `"string"`,
`"hash"`, `"list"`, `"set"`, `"zset"`, `"stream"`, or `"none"` if the key doesn't
exist. Each type has its own read/write family:

```python
# Hash: field/value pairs
r.hset("user:101", mapping={"name": "Ana", "plan": "pro"})
r.hgetall("user:101")              # {'name': 'Ana', 'plan': 'pro'}

# List: ordered sequence (newest first with LPUSH)
r.lpush("recent:101", "event:8")
r.lrange("recent:101", 0, 9)       # ['event:8', ...]
```

### Naming keys so services don't collide

The standard Redis convention is `object:id`, adding a colon-separated segment for each
distinct piece of data belonging to that object:

```text
  Key                   Type     What it holds
  --------------------------------------------------------
  user:101              hash     Profile (name, email, plan)
  user:101:last_login   string   Unix timestamp of last login
  recent:101            list     Recently viewed events
```

Following **one prefix per kind of data, one type per prefix** prevents accidental
overwrites and makes keys easy to inspect, audit, and restrict with ACLs. Alternatively,
when a new attribute belongs to an existing hash, you can store it as another field
inside that hash (`r.hset("user:101", "last_login", ts)`) instead of creating a second
key.

## Common traps

- **Catching `WRONGTYPE` in the reader.** Swallowing the error or deleting the key in
  the reader hides the real bug: another service is silently destroying your data. Fix
  the colliding writer instead.
- **Mismatched reader commands.** Calling `SMEMBERS` on a list key throws `WRONGTYPE`
  even when nobody overwrote it. Always match your read commands to the type the owner
  writes (`LRANGE` for lists, `HGETALL` for hashes, `SMEMBERS` for sets).

## Try it

Before the run, Redis is seeded with five user profile hashes (`user:101` through
`user:105`). `main.py` simulates three services: `record_login` currently overwrites
`user:{user_id}` with `r.set(...)`, `viewed` pushes events into the list
`recent:{user_id}`, and `recently_viewed` reads `recent:{user_id}` with `r.smembers`.

Fix `record_login` and `recently_viewed` so that:

1. No command returns `WRONGTYPE`.
2. All five `user:101`..`user:105` profiles remain hashes with their original fields.
3. Logins are still recorded without clobbering profiles, and `recent:*` keys stay lists.
4. The program prints `{"pages": 5, "errors": 0}`.

### What to look for

The starter prints five `WRONGTYPE` errors and leaves `user:101` as a `string` in the
**Keys** tab. After your fix, all five profiles stay `hash` keys, `recent:*` keys are
`list` keys, and the **Commands** tab shows zero errors.

