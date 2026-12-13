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

Every gigtix service shares the same Redis password and connects as the `default` user,
which can run any command on any key. One afternoon, a developer accidentally runs the web
app's integration test suite against production instead of localhost. The teardown calls
`FLUSHALL`, and every live order disappears.

Redis did nothing wrong: `default` is a superuser. The fix is **least privilege** — giving
each application its own ACL user limited to the exact key prefixes and commands it needs.

## How Redis ACL rules work

Since Redis 6, `ACL SETUSER` lets you create per-application users with independent
passwords, key patterns, and command permissions. Rules are evaluated left to right:

```text
ACL SETUSER gigtix-web on >s3cret ~cache:* +get +set
            │          │  │       │        │
            │          │  │       │        allowed commands
            │          │  │       allowed key patterns
            │          │  password
            │          enabled
            username
```

A brand-new user starts with **zero permissions** — no commands and no keys. From there,
you grant only what the service requires:

- **Key patterns** (`~cache:*`, `~session:*`): glob patterns restricting which keys the
  user may touch. In `redis-py`, pass `keys=["cache:*", "session:*"]`.
- **Commands**: allow individual commands (`+get`, `+set`, `+del`), subcommands
  (`+client|setname`, `+client|setinfo`), or categories (`+@read`, `+@write`; run
  `ACL CAT` to list all categories). Prefix with `-` to subtract.

Before executing any command, Redis checks **both** the command permission and every key
argument (`ACLCheckAllPerm`). A denied command returns `-NOPERM` (which `redis-py` raises
as `redis.exceptions.NoPermissionError`) while keeping the connection open:

```text
GET orders:1
-NOPERM No permissions to access a key
FLUSHALL
-NOPERM User gigtix-web has no permissions to run the 'flushall'
command
```

A bad password raises `AuthenticationError` instead. Clients authenticate via
`username=` and `password=` (or `redis://user:password@host:port`).

> [!TIP]
> Prefer an **allow-list** of explicit commands over `+@all -flushall -config`. A
> deny-list breaks down every time a new Redis version introduces a command you forgot to
> block, whereas an allow-list stays tight automatically.

## Don't forget client handshake commands

When `redis-py` connects with `client_name="gigtix-web"`, it automatically sends
`CLIENT SETNAME` and `CLIENT SETINFO` right after `AUTH`. If your user's command list
omits `+client|setname` (and `+client|setinfo`), the connection fails during handshake
before your first `SET` or `GET` even runs.

## Common traps

- **Restricting commands while leaving `keys=["*"]`.** Even if `FLUSHALL` is blocked, a
  user with `+get` and `~*` can still read `orders:1` — key patterns and commands are
  checked independently.
- **Using `+@all -flushall`.** `FLUSHDB`, `CONFIG`, `DEBUG`, `ACL`, and `KEYS` remain
  wide open. List the commands the web app actually calls instead.
- **Omitting `+client|setname` / `+client|setinfo`.** `redis-py` sends these subcommands
  on connect when `client_name` is set; missing them causes `NoPermissionError` on the
  very first command.

## Try it

This lab seeds 20 `orders:*` keys. `main.py` connects as `admin` (`default`), creates the
`gigtix-web` user, reconnects as `gigtix-web` (with `client_name="gigtix-web"`), stores
and reads `cache:*` and `session:*` keys, deletes a cache key, and then attempts three
forbidden operations: reading `orders:1`, calling `FLUSHALL`, and calling `CONFIG SET`.

1. Run the starter first: all three forbidden actions print `ALLOWED` and all 20 orders
   are wiped.
2. In `admin.acl_setuser("gigtix-web", ...)`, narrow `keys` to only the key prefixes the
   web app owns (`cache:*` and `session:*`), and replace `commands=["+@all"]` with a
   minimal allow-list covering its operations (`SET`, `GET`, `DEL`, plus `CLIENT SETNAME`
   and `CLIENT SETINFO` for the `redis-py` handshake).

### What to look for

`gigtix-web` stores, reads, and deletes its `cache:*` and `session:*` keys without error;
all three forbidden attempts print `refused` with a `NOPERM` message (visible as `NOPERM`
errors on `gigtix-web` in the Commands tab); and `orders still there: 20` confirms none of
the orders were touched.

