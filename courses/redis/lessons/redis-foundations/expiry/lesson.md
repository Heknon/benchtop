---
title: Keys that expire
summary: Give session keys a lifetime in the same command that writes them, and read TTL's answers, including −1 and −2.
kind: code
minutes: 7
stage: happy
concepts: [ttl-expiry]
assumes: [Your first keys]
sources:
- "target/redis/src/expire.c#expireGenericCommand"
- "target/redis/src/t_string.c#setGenericCommand"
- "docs/evidence/basics.py"
runtime: {timeout: 20}
redis:
  topology: standalone
checks:
- id: sessions
  type: keys
  title: All 20 session keys exist
  pattern: "session:*"
  count: 20
- id: ttl
  type: keys
  title: Every session expires in 30 minutes
  pattern: "session:*"
  count: 20
  ttl: {min: 1790, max: 1800}
  hint: "TTL is in seconds: 30 minutes is 1800."
- id: one-command
  type: commands
  title: Each session was written with its expiry in one command
  cmd: [EXPIRE, PEXPIRE, EXPIREAT, PEXPIREAT]
  args: ["~^session:"]
  count: {max: 0}
  fail: Your program set the expiry with a separate command after writing the session.
  hint: If the program stops between the two commands, the session never expires. SET takes the expiry as an option.
- id: settings
  type: keys
  title: "`settings:site` does not expire"
  pattern: "settings:site"
  count: 1
  no_ttl: true
- id: report
  type: report
  title: "Your report shows what TTL returns for each case"
  json: {session: {min: 1790, max: 1800}, forever: -1, missing: -2}
  hint: "Report what `r.ttl(key)` returns, as numbers."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The Keys tab shows each key's TTL after the run: the starter's sessions show none."
- "`r.set(key, value, ex=seconds)` sends `SET key value EX seconds`; `px=` takes milliseconds."
- "TTL answers a number of seconds for a key that expires, and two special values for the other cases."
---

A login creates a session key. If nothing ever deletes it, Redis keeps it for as long as
the server runs: a year later it still holds every session anyone ever opened, and a
stolen token from last spring still works. Deleting sessions from your own code means a
cleanup job, which has to find them first and runs late when it runs at all.

Redis can do it for you. Every key can carry an **expiry**: a moment after which Redis
treats the key as gone. A read of an expired key answers as if it never existed, and the
server reclaims the memory, both when a client touches the key and in a background
sweep (`activeExpireCycle` in `expire.c`).

### Setting an expiry

```python
r.set("session:9f2c", "ana", ex=1800)       # SET session:9f2c ana EX 1800
r.set("otp:ana", "481266", px=90_000)        # PX: milliseconds
r.expire("cart:ana", 3600)                   # add an expiry to a key that exists
```

`EX` and `PX` are options of SET, so the value and its lifetime arrive in one command.
`EXPIRE` adds or changes the expiry of a key that already exists. Writing the key and
then calling EXPIRE works, until the process dies between the two calls: then the key
has no expiry and stays for ever.

### Reading it back

`TTL key` returns the seconds left (`PTTL` the milliseconds). It has two special
answers, and code that checks expiry has to tell them apart:

| TTL returns | Meaning |
|---|---|
| a positive number | the key expires in that many seconds |
| −1 | the key exists and has no expiry |
| −2 | the key does not exist (never written, deleted or already expired) |

## Common traps

- **Two commands instead of one.** SET followed by EXPIRE leaves a window where the key
  has no expiry; the check counts EXPIRE commands on session keys.
- **Milliseconds where seconds were meant.** `ex=1800000` keeps a session for 20 days.
- **Reading −1 as "expired".** −1 means "never expires"; a missing key is −2.

## Try it

Change the starter so that:

1. every `session:*` key expires 30 minutes after it is written, set in the SET itself,
2. `settings:site` keeps no expiry,
3. the program prints one JSON line with what TTL returns for `session:tok000`
   (`session`), `settings:site` (`forever`) and `session:nobody` (`missing`).

### What to look for

The Keys tab lists 20 sessions, each with a TTL just under 1800 seconds, and
`settings:site` with none. The Commands tab shows one SET per session and no EXPIRE.
