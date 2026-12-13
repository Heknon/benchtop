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

Every time a user signs in, your app writes a session key like `session:tok000`. If
nothing ever deletes those keys, Redis keeps them in RAM for as long as the server
stays up: a year later, memory is packed with dead sessions and a stolen token from
last spring still works. Writing your own cleanup cron job means scanning the keyspace
periodically, and it always runs late when it runs at all.

Redis handles lifetimes natively. Any key can carry an **expiry** (TTL — time to live):
a deadline after which Redis treats the key as gone.

### How Redis expires keys under the hood

Redis does not spawn a timer thread per key. Instead, it stores each expiring key's
deadline in an internal expires table and reclaims expired keys in two ways:

1. **Lazy expiry:** whenever a client reads or writes a key, Redis checks its deadline
   first. If the deadline has passed, Redis deletes the key on the spot and replies as
   if it never existed.
2. **Active expiry:** a background cycle periodically samples keys with expiries and
   deletes any that have expired, so keys nobody ever reads again still free their RAM.

### Setting a key and its expiry in one command

You can attach a lifetime directly inside `SET` with `ex=` (seconds) or `px=`
(milliseconds):

```python
r.set("session:9f2c", "ana", ex=1800)    # SET session:9f2c ana EX 1800 (30 min)
r.set("otp:ana", "481266", px=90_000)    # SET otp:ana 481266 PX 90000 (90 sec)
```

Redis also has `EXPIRE` (`r.expire("cart:ana", 3600)`) to add or extend a lifetime on a
key that already exists — useful for hashes, lists, or sliding sessions. Avoid writing a
string with `SET` and then calling `EXPIRE` in a second command:

```text
  app -> SET session:tok000 ana       (key created, no TTL)
  app crashes / network drops here!
  app -X EXPIRE session:tok000 1800   (never arrives)
```

If the process dies or the connection drops in that gap, the session key stays in Redis
forever. Putting `ex=` on `SET` makes the write and its lifetime a single atomic step.

### Reading TTL back

`r.ttl(key)` returns the remaining lifetime in seconds (`r.pttl(key)` returns
milliseconds). It uses two negative sentinel values that you must tell apart:

| `r.ttl(key)` returns | Meaning |
|---|---|
| `>= 0` | Seconds left before the key expires |
| `-1` | The key exists and has **no expiry** (lives forever) |
| `-2` | The key **does not exist** (missing, deleted, or already expired) |

> [!TIP]
> Check `ttl == -2` for missing keys and `ttl == -1` for persistent keys. Checking
> `if r.ttl(key) < 0:` lumps "never expires" and "doesn't exist" into the same branch.

## Common traps

- **Two commands instead of one.** Calling `r.set(...)` followed by `r.expire(...)`
  leaves a crash window where the key has no TTL. Pass `ex=` directly to `r.set`.
- **Milliseconds passed to `ex=`.** `ex=` takes seconds, not milliseconds — writing
  `ex=1800000` keeps a 30-minute session alive for 20 days.
- **Confusing `-1` with "expired".** An expired key is gone, so `TTL` returns `-2`.
  `-1` means the key is still there and will never expire.

## Try it

`main.py` writes 20 session keys (`session:tok000` through `session:tok019`) with no
expiry, writes a permanent `settings:site` key, and prints a JSON report with `None`
placeholders. Update `main.py` so that:

1. Every `session:*` key expires after `SESSION_TTL` seconds (30 minutes), set inside
   the `SET` command itself.
2. `settings:site` stays permanent (no expiry).
3. The printed JSON reports the integer `r.ttl(...)` values for `session:tok000`
   (`session`), `settings:site` (`forever`), and `session:nobody` (`missing`).

### What to look for

In the **Keys** tab, all 20 `session:*` keys should show a TTL just under `1800`
seconds, while `settings:site` has none. In the **Commands** tab, each session should
be written with a single `SET ... EX 1800` and zero `EXPIRE` commands.

