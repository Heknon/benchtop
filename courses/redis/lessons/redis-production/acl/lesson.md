---
title: A user per application
summary: Give the web app its own Redis user that can reach its own keys with its own commands, so a bug or a leaked password can't flush the orders.
kind: code
minutes: 7
stage: failure
concepts: [acl-auth]
assumes: [Your first keys]
sources:
- "target/redis/src/acl.c#aclCommand"
- "target/redis/src/acl.c#ACLCheckAllPerm"
- "docs/evidence/extras.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - {gen: strings, pattern: "orders:{i}", value: paid, count: 20}
checks:
- id: job
  type: commands
  title: "`gigtix-web` stores pages and sessions"
  cmd: SET
  client: gigtix-web
  args: ["~^(cache|session):"]
  err: none
  count: {min: 2}
  hint: "Connect as the new user with `client_name=\"gigtix-web\"`, as the starter does, so the lab can tell its commands from the admin's. If it can't even connect, read the error: redis-py sends a command of its own right after AUTH."
- id: reads
  type: commands
  title: "`gigtix-web` reads its pages and sessions back"
  cmd: GET
  client: gigtix-web
  args: ["~^(cache|session):"]
  err: none
  count: {min: 2}
- id: own-keys
  type: commands
  title: "Nothing `gigtix-web` does with its own keys is refused"
  client: gigtix-web
  args: ["~^(cache|session):"]
  err: NOPERM
  count: {max: 0}
  hint: "Every command the app uses on its keys (SET with EX, GET, DEL) must be in the user's command list."
- id: no-orders
  type: commands
  title: "`gigtix-web` is refused when it reads an order"
  cmd: GET
  client: gigtix-web
  args: ["~^orders:"]
  err: NOPERM
  count: {min: 1}
  fail: "`gigtix-web` read an order, or never tried: no GET of an `orders:` key from it was refused."
  hint: "Key patterns (`~pattern`) decide which keys a user may touch. `~*` or `allkeys` is every key."
- id: no-flush
  type: commands
  title: "`gigtix-web` is refused FLUSHALL"
  cmd: FLUSHALL
  client: gigtix-web
  err: NOPERM
  count: {min: 1}
  fail: "No FLUSHALL from `gigtix-web` was refused: it ran, or it was never sent."
  hint: "`+@all` allows every command, FLUSHALL included. List the commands the app needs instead (or start from a category and subtract)."
- id: no-config
  type: commands
  title: "`gigtix-web` is refused CONFIG SET"
  cmd: CONFIG
  client: gigtix-web
  err: NOPERM
  count: {min: 1}
  fail: "No CONFIG command from `gigtix-web` was refused: it ran, or it was never sent."
- id: orders
  type: keys
  title: All 20 orders are still there
  pattern: "orders:*"
  count: 20
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Run the starter and read what it prints: every forbidden action says ALLOWED, and the orders are gone."
- "An ACL rule list reads left to right: `on`, a password (`>secret`, or `passwords=[\"+secret\"]` in redis-py), key patterns (`~cache:*`), commands (`+get`, `+@read`, `-flushall`)."
- "redis-py's `acl_setuser(name, enabled=True, passwords=[...], keys=[...], commands=[...])` builds that list for you; `ACL GETUSER gigtix-web` shows what you got."
---

Every gigtix service connects to Redis with the same password, as the `default` user, who
may run any command on any key. One afternoon a developer runs the web app's test suite
against what they thought was their local Redis. Its teardown calls `FLUSHALL`. The
orders were not local.

Nothing in Redis was broken: the `default` user is allowed to do that, and so is anyone
who has its password. The fix is to stop sharing it.

### ACL users

Since Redis 6 a server can have many users, each with its own password and its own
rules (`ACL SETUSER`, implemented in `acl.c`). A rule list reads left to right:

```text
ACL SETUSER gigtix-web on >s3cret ~cache:* +get +set
            |          |  |       |        |
            |          |  |       |        commands it may run
            |          |  |       key patterns it may touch
            |          |  a password
            |          enabled
            the user's name
```

Commands are granted one by one (`+get`), by subcommand (`+client|setname`), or by
category (`+@read`, `+@write`, `+@dangerous`; `ACL CAT` lists them). `-` removes. A user
starts with nothing: no commands, no keys. Every command is checked against both lists
(`ACLCheckAllPerm`); a refusal is an error reply, and the connection stays open:

```text
GET orders:1
-NOPERM No permissions to access a key
FLUSHALL
-NOPERM User gigtix-web has no permissions to run the 'flushall'
command
```

redis-py raises `NoPermissionError` for those, and `AuthenticationError` for a wrong
password. A client authenticates as a user with `username=` and `password=`, or with
`redis://user:password@host:port` in a URL.

The rules should describe what the application does, so they are short and readable: the
key families it owns and the commands its code calls. Granting `+@all` and subtracting
the scary ones is a deny-list, and every command added to Redis later is allowed by
default.

### The task

`main.py` connects as the admin (`REDIS_URL`, the `default` user), creates a user for the
web app, connects as that user with `client_name="gigtix-web"`, caches a page, stores a
session, and then tries three things the web app has no business doing: reading an order,
`FLUSHALL`, and `CONFIG SET`. The starter's user is as powerful as `default`, so all three
succeed and the 20 orders are gone.

Change the user's rules so that the web app can still do its job on `cache:*` and
`session:*`, and the three attempts are refused.

## Common traps

- **`~*` with a short command list.** The commands are limited, but `GET orders:1` still
  works: keys and commands are separate lists.
- **`+@all -flushall`.** FLUSHDB, CONFIG, DEBUG and KEYS are still allowed.
- **Forgetting what the client library sends.** redis-py sends `CLIENT SETNAME` when a
  `client_name` is set, and `CLIENT SETINFO`, right after authenticating; a user without
  `CLIENT SETNAME` can't even connect.

## Try it

Run the starter and read its last four lines. Then narrow the user's keys and commands
until the attempts are refused and the job still works.

### What to look for

The page and the session are stored and read back by `gigtix-web`; the three forbidden
attempts print `refused` with a `NOPERM` message, and the Commands tab shows them as
errors on the `gigtix-web` connection. The orders are all still there.
