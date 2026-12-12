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

Redis keys live in one flat namespace, and every key has one **type**, fixed by the
command that created it: SET makes a string, HSET a hash, LPUSH a list, SADD a set. Each
command works on one type. Ask for the wrong one and Redis refuses:

```text
WRONGTYPE Operation against a key holding the wrong kind of value
```

Nothing stops two parts of a system from choosing different types for the same key.
Usually it is two teams: one stores user profiles as hashes at `user:<id>`, another
records the last login at `user:<id>` too, as a string. The second team's SET doesn't
fail. **SET replaces any key, whatever its type**, so the profile is silently gone, and
the error shows up later, on the next HGETALL, in the first team's code.

`TYPE key` tells you what a key holds (`string`, `hash`, `list`, `set`, `zset`,
`stream`, `none`), and `r.type(key)` in redis-py.

### Names that say what a key is

The usual convention is `object:id`, with a further segment for each separate piece of
data about that object:

```text
user:101               hash     the profile (name, email, plan)
user:101:last_login    string   a Unix timestamp
recent:101             list     recently viewed events, newest first
```

One prefix per kind of data, one type per prefix. It makes collisions unlikely, and it
makes keys findable: SCAN with `MATCH user:*:last_login`, access rules per prefix (ACLs),
memory reports per prefix. The other way to avoid a second key is to store the value
inside the structure that already exists: `HSET user:101 last_login 1765500000`.

## Common traps

- **Fixing the reader instead of the writer.** Catching WRONGTYPE, or deleting the key
  and starting over, hides that one service destroys another's data.
- **Two readers, two types.** A list read with SMEMBERS fails the same way; agree on
  the type with whoever writes the key.

## Try it

`main.py` plays three services. Before the run Redis holds five profiles, `user:101` to
`user:105`, as hashes. Change `record_login` and `recently_viewed` so that:

- no command gets WRONGTYPE,
- the profiles stay hashes with all their fields,
- logins are still recorded, and recently viewed events stay lists,
- the program reports `{"pages": 5, "errors": 0}`.

### What to look for

The starter prints five WRONGTYPE errors, and the Keys tab shows `user:101` as a string.
With your fix the profiles are hashes after the run and the Commands tab has no errors.
