---
title: appendfsync and its price
summary: Measure what each fsync policy costs a writer on this machine, pick one on purpose, and apply it.
kind: code
minutes: 8
stage: options
concepts: [aof-fsync]
assumes: [What survives a restart]
sources:
- "target/redis/src/aof.c#flushAppendOnlyFile"
- "target/redis/redis.conf:1473"
- "docs/evidence/memory.py"
runtime: {timeout: 60}
redis:
  topology: standalone
checks:
- id: measured
  type: report
  title: Your report has a throughput for each of the three policies
  json: {always: {min: 50}, everysec: {min: 50}, "no": {min: 50}}
  hint: "Report orders per second under `always`, `everysec` and `no` as numbers, as the starter does."
- id: writes
  type: commands
  title: The numbers come from real writes (at least 1,000 per policy)
  cmd: SET
  err: none
  count: {min: 3000}
- id: cost
  type: report
  title: "The measurement shows what `always` costs: clearly slower than `everysec`"
  json: {always_vs_everysec: {gt: 0, lt: 0.85}}
  fail: Your report shows `always` about as fast as `everysec`, so the measurement did not capture the cost of an fsync per write.
  hint: "On this lab `always` is roughly half as fast as `everysec` for one writer. If yours are equal, check what `appendfsync` acts on while you measure: `INFO persistence` shows `aof_enabled`."
- id: aof
  type: config
  title: The server runs with an append-only file
  key: appendonly
  equals: "yes"
  hint: "`appendfsync` decides how often the append-only file is flushed; with `appendonly no` there is no such file."
- id: recommended
  type: report
  title: Your recommendation fits the orders service's requirements
  json: {recommended: everysec}
  hint: "Reread the service's requirements in the task: which failures must lose nothing, and which may lose a second?"
- id: applied
  type: config
  title: The server runs with the policy you recommend
  key: appendfsync
  equals: everysec
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Look at the three numbers the starter prints. Should a policy that waits for the disk on every write be as fast as one that waits once a second?"
- "`CONFIG SET appendonly yes` creates the file (a background rewrite writes the current data into it first; `aof_rewrite_in_progress` in `INFO persistence` goes back to 0 when it is done)."
---

An engineer runs a quick benchmark comparing `appendfsync always`, `everysec`, and `no`
for gigtix's orders service. All three policies print the exact same throughput, so the
team shrugs and turns on `always` — "maximum safety for free!" Two weeks later, when AOF
is actually enabled in production, single-client write latency spikes and order throughput
drops sharply.

To choose `appendfsync` on purpose, you need to understand the gap between writing bytes
to a file and forcing them onto physical storage.

## OS page cache vs disk `fsync`

Calling `write(2)` copies bytes into the operating system's **page cache** in RAM and
returns immediately; the kernel flushes dirty pages to disk asynchronously later. Calling
`fsync(2)` blocks until the storage device confirms the bytes are durable on disk.

Redis appends every write command to the AOF (`write(2)`) before replying `+OK` to the
client. `appendfsync` decides when `fsync(2)` runs:

```text
SET order:1 ...
   │
   ▼
Redis executes in RAM ──► write(2) to OS page cache
                              │
   ┌──────────────────────────┴───────────────────────────┐
   │ always:   fsync(2) NOW, then reply OK                │
   │ everysec: reply OK; background thread fsyncs ~1/sec  │
   │ no:       reply OK; OS flushes whenever it chooses   │
   └──────────────────────────────────────────────────────┘
```

| `appendfsync` | When `fsync(2)` runs | Process crash (`kill -9`) loses | Power cut / OS crash loses |
|---|---|---|---|
| `always` | every event-loop pass, before replying | nothing | nothing acknowledged |
| `everysec` (default) | once per second on a background thread | nothing | up to ~1 s (up to 2 s if disk stalls) |
| `no` | whenever the OS flushes (often ~30 s) | nothing | everything unflushed in page cache |

Because a `kill -9` kills the Redis process without clearing the OS page cache, all three
policies survive a process crash equally well. The real trade-off is between **power-cut
durability** and **per-write latency**.

Under `always`, Redis calls `fsync` once per event-loop pass. Many concurrent writers
amortize that cost across one `fsync`, whereas a single synchronous writer — like an order
handler issuing one `SET` at a time — pays a full disk `fsync` on every single write.

> [!TIP]
> If only a few critical writes (like payments) must be on disk before you reply, keep
> `appendfsync everysec` globally and call `WAITAOF 1 0 <timeout>` (Redis 7.2+) after
> those specific writes to pay the `fsync` cost only when you need it.

## Enabling AOF before benchmarking

Redis happily accepts `CONFIG SET appendfsync always` even when `appendonly` is `no` —
there is simply no AOF file to flush, so all three policies measure identically. When you
turn AOF on at runtime with `CONFIG SET appendonly yes`, Redis starts a background rewrite
to create the initial file; wait until `aof_rewrite_in_progress` in `INFO persistence`
returns to `0` before benchmarking:

```python
r.config_set("appendonly", "yes")
while r.info("persistence")["aof_rewrite_in_progress"]:
    time.sleep(0.05)
```

## Common traps

- **Benchmarking `appendfsync` with `appendonly no`.** `CONFIG SET appendfsync` succeeds
  silently even when AOF is off, making `always` look just as fast as `everysec`.
- **Pipelining the benchmark.** Batching commands into one event-loop pass lets dozens of
  writes share a single `fsync`, hiding the worst-case latency a sequential writer pays.
- **Picking `always` by default.** If your failure budget already tolerates a 1-second
  window on a power cut (for instance, because a replica in another rack has the writes),
  `always` taxes every write for durability you did not need.

## Try it

`main.py` benchmarks single-client sequential writes (`WRITES = 1500` per policy, two
interleaved rounds) under `always`, `everysec`, and `no`, then chooses `recommended` and
persists it. Right now all three numbers come out identical because AOF is never enabled.

The orders service's durability requirements:
- A Redis process crash must lose zero acknowledged orders.
- A power cut may lose up to ~1 second of orders (a replica in another rack holds them).

1. Run the starter and observe that `always`, `everysec`, and `no` report nearly identical
   rates, causing the script to recommend `always`.
2. Enable AOF (`appendonly yes`) before the benchmark loop and wait for
   `aof_rewrite_in_progress` to reach `0` so each policy actually flushes the AOF.
3. Re-run and verify that `main.py` measures the real cost of `always`, computes
   `always_vs_everysec`, recommends `everysec`, and leaves Redis running with
   `appendonly yes` and `appendfsync everysec`.

### What to look for

With AOF active, `always` should be noticeably slower than `everysec` (`always_vs_everysec`
below `0.85`, typically around half to two-thirds depending on disk speed), `recommended`
should be `"everysec"`, and the server's final config should have `appendonly yes` and
`appendfsync everysec`.

