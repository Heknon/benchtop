---
title: Stale reads from a replica
summary: Send most profile reads to a replica, and make sure a user who has just saved their profile sees the change.
kind: code
minutes: 8
stage: failure
concepts: [async-replication, read-replicas]
assumes: [Your first keys]
sources:
- "target/redis/src/replication.c#replicaofCommand"
- "target/redis/redis.conf:598"
- "docs/evidence/replication.py"
runtime: {timeout: 30}
redis:
  topology: replicated
  replicas: 1
  seed:
  - {gen: strings, pattern: "profile:{i}", value: "fan {i}", count: 50}
  events:
  - {op: delay, node: primary, internal: true, ms: 200, note: "the replication link to replica-1 is 200 ms slow"}
checks:
- id: fresh
  type: commands
  title: "All 20 confirmation pages show the name the user just saved"
  cmd: SET
  args: "^shown:(\\d+) fan \\1 v2$"
  count: 20
  pass: "20 of 20 `shown:` pages hold the name the user had just saved."
  fail: "Not every `shown:<user>` page holds the new name `fan <user> v2`: some reads after an edit returned the name from before it."
  hint: "Where did `view(user, user)` read from, and had that server received the edit yet?"
- id: no-stale
  type: commands
  title: "No confirmation page shows the old name"
  cmd: SET
  args: "^shown:(\\d+) fan \\1$"
  count: {max: 0}
  pass: "No `shown:` page holds a name from before the edit."
  fail: "Some `shown:<user>` pages hold the old name `fan <user>`: the read went to the replica before the edit reached it."
- id: replica-reads
  type: commands
  title: "Most reads went to the replica (at least 180 of 220)"
  cmd: GET
  node: replica-1
  err: none
  count: {min: 180}
  hint: "Only the editing user's own read needs the primary. The 200 reads by other visitors can stay on the replica."
- id: exit
  type: exit
  title: The program finished without an error
  hint: "A write sent to the replica fails with `ReadOnlyError`: writes always go to the primary."
hints:
- "The program knows when a user last wrote. A read by that same user shortly afterwards is the one that must not be stale."
- "Keep the time of each user's last edit; for a couple of seconds after it, send that user's own reads to `primary`, everyone else's to `replica`."
- "Sleeping before the read also passes here, but it guesses the lag: the link is 200 ms slow in this lab and can be seconds on a busy primary."
---

A user saves a new display name, the page reloads, and it shows the old name. They save
again. Nothing is wrong with the write: the page read the profile from a **replica**, and
the replica had not received the change yet.

Redis replication is **asynchronous**. The primary applies a write, replies `OK` to the
client, and only then streams the write to its replicas. A replica is always some amount
behind: a millisecond on a quiet LAN, seconds on a busy primary or a slow link. Replicas are
read-only (`replica-read-only yes` is the default), so writes must go to the primary; reads
can go to either.

```text
time  client            primary           replica-1
  0   SET profile:7 ->  applies, OK
  1   GET profile:7 ------------------->  "fan 7"     (old)
200                     stream --------->  applies
201   GET profile:7 ------------------->  "fan 7 v2"
```

That is fine for most reads. Someone browsing other people's profiles does not notice a
name that is 200 ms old. It is not fine for **read-your-writes**: the user who just made
the change expects to see it.

The usual fix keeps the replica for everyone else and sends a user's *own* reads to the
primary for a short window after they write:

```python
if viewer == user and time.monotonic() - last_write[user] < 2.0:
    return primary.get(key)     # this user just wrote: read the primary
return replica.get(key)         # everyone else: the replica is good enough
```

| Environment variable | What it is |
|---|---|
| `REDIS_URL` | the primary |
| `REDIS_REPLICA_URL` | `replica-1`, which replicates from the primary |

In this run the replication link is slowed to 200 ms, so a read right after a write is
stale every time, not just occasionally.

### The task

`main.py` simulates a profile service: 20 users each change their name to `fan <n> v2` and
then see their confirmation page (`view(user, user)`, saved as `shown:<user>`), and 200
other views of random profiles happen in between. Today every read goes to the replica.
Change `view` so that a user's own read after an edit sees the edit, while most reads stay
on the replica.

## Common traps

- **Reading back from the replica.** The write returned `OK`, so the value must be there.
  It is, on the primary.
- **Sending every read to the primary.** It is always fresh, and the replica does nothing:
  the primary now carries all the load the replica was added to take.

## Try it

Run the starter first and look at the `shown:` keys in the **Keys** tab: each holds the old
name. Then route the editing user's read to the primary and run it again.

### What to look for

In **Commands**, the Node column: `SET profile:*` and `SET shown:*` on `primary`, about one
`GET` in eleven on `primary` and the rest on `replica-1`.
