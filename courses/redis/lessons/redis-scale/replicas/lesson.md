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

A user updates their display name, the page reloads, and it still shows the old name. They
hit Save again, convinced the form is broken. Nothing is wrong with the write: the page
read the profile from a **replica**, and the replica had not caught up yet.

## Why replicas lag behind

Redis replication is **asynchronous**. When the primary executes a write, it applies the
change to its own memory, replies `OK` to the client immediately, and appends the command
to its replication stream. Replicas pull that stream over a separate TCP connection and
replay each command in order.

```text
time  client          primary           replica-1
   0  SET profile:7 -> applies, OK
   1  GET profile:7 ------------------> "fan 7"     (stale)
 200                  repl stream ----> applies
 201  GET profile:7 ------------------> "fan 7 v2"  (fresh)
```

Because the primary does not wait for replicas before replying `OK`, a replica is always
some amount behind: less than a millisecond on a quiet LAN, or hundreds of milliseconds to
several seconds during write spikes or network congestion. By default, replicas are also
read-only (`replica-read-only yes`), so every write must go to the primary (writing to a
replica raises `ReadOnlyError`), while reads can go to either.

For most traffic, a small lag is invisible: another visitor browsing profiles does not care
if a display name is 200 ms old. It breaks **read-your-writes** consistency: the person who
just edited their own profile expects the confirmation page to reflect their change right
away.

## Sticky-primary reads

You do not have to abandon replicas to fix read-your-writes. Keep sending general reads to
the replica, and route a user's *own* reads to the primary for a short sticky window after
they write:

```python
import time

STICKY_S = 2.0
last_write: dict[int, float] = {}

def edit(user: int, name: str) -> None:
    primary.set(f"profile:{user}", name)
    last_write[user] = time.monotonic()

def view(viewer: int, user: int) -> str | None:
    recent = time.monotonic() - last_write.get(user, -1e9) < STICKY_S
    client = primary if (viewer == user and recent) else replica
    return client.get(f"profile:{user}")
```

Using `time.monotonic()` avoids bugs if the system clock jumps, and a 2-second window is
long enough for typical replication lag to clear while keeping almost all read traffic on
the replica.

> [!NOTE]
> Sleeping before reading can mask lag in a test, but it is a brittle fix in production:
> you are guessing how far behind the replica is, and every confirmation page pays that
> sleep in latency.

| Environment variable | What it points to |
|---|---|
| `REDIS_URL` | the primary (accepts reads and writes) |
| `REDIS_REPLICA_URL` | `replica-1`, replicating from the primary (read-only) |

## Common traps

- **Reading back from the replica right after `OK`.** An `OK` from the primary only means
  the primary applied the write in memory; it says nothing about whether any replica has
  received it yet.
- **Routing every read to the primary.** Every read is fresh, but the replica sits idle
  and the primary absorbs all the read load you added a replica to offload.
- **Sending writes to `replica`.** Replicas reject writes with `ReadOnlyError` by default.

## Try it

In this lab, the replication link to `replica-1` is slowed by 200 ms so stale reads happen
consistently rather than only under load.

`main.py` simulates a profile service: 20 users each change their display name to
`fan <n> v2` and immediately load their confirmation page (`view(user, user)`, saved under
`shown:<user>`), while 200 reads by other visitors happen in between. Right now, `view`
sends every read to `replica`.

1. Run the starter as-is and inspect the `shown:*` keys in the **Keys** tab: every user
   saw their old name.
2. Update `edit` and `view` in `main.py` so a user who just edited their profile reads
   their own profile from `primary`, while other visitors keep reading from `replica`.
3. Run it again and confirm all 20 `shown:*` keys have the updated names while at least
   180 of the 220 `GET` commands still hit `replica-1`.

### What to look for

In the **Commands** tab, check the **Node** column: `SET profile:*` and `SET shown:*` all
run on `primary`, roughly 1 in 11 `GET` commands runs on `primary` (the 20 confirmation
views), and the remaining 200 `GET` commands run on `replica-1`.
