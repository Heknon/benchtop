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

The previous lesson turned the append-only file on. One setting decides most of what it
costs and most of what it protects: `appendfsync`, how often Redis forces the file to the
disk.

Writing to a file and having it on the disk are different things. `write(2)` hands the
bytes to the operating system's page cache and returns at once; the kernel writes them to
the device some seconds later. `fsync(2)` waits until the device confirms. Redis appends
to the AOF before it replies to the client (`flushAppendOnlyFile` in `aof.c`), and
`appendfsync` chooses when it calls `fsync`:

| `appendfsync` | fsync | A process crash loses | A machine or OS crash loses |
|---|---|---|---|
| `always` | before replying, for the writes of each event-loop pass | nothing | nothing acknowledged |
| `everysec` (default) | once a second, in a background thread | nothing | about the last second (up to two if the disk is slow) |
| `no` | when the kernel decides (often 30 s) | nothing | everything the kernel hadn't written yet |

The second column is why `everysec` passed the `kill -9` in the previous lesson: the
process died, the page cache didn't. The third column is where the policies differ.

`always` makes one fsync per pass of Redis's event loop, so many clients writing at
once share each fsync. One client writing one command at a time pays for an fsync on
every write. That is the case to measure, because it is the worst one, and it is how a
simple order handler behaves.

For a single write that must be on disk before you answer, Redis 7.2 and later also have
`WAITAOF numlocal numreplicas timeout`: it blocks the calling client until its earlier
writes are fsynced locally and/or on replicas, whatever `appendfsync` says. That pays the
price per important write instead of on every write.

### The task

`main.py` measures orders per second for one client writing one order at a time under
each policy, prints the numbers, picks a policy with a simple rule and applies it. Its
numbers are wrong: all three policies come out the same, and the rule then recommends
`always`, which is free if the measurement is to be believed.

The orders service's requirements:

- a crash of the Redis process must not lose an acknowledged order;
- on a power cut, losing up to a second of orders is acceptable, because the replica in
  the other rack has them.

Fix the measurement so that it measures what each policy costs, report the three
throughputs with `always_vs_everysec` (their ratio) and the policy you recommend, and
leave the server running with that policy.

## Common traps

- **Measuring a setting that has nothing to act on.** `appendfsync` is accepted, and
  reported by `CONFIG GET`, while `appendonly` is `no`.
- **Measuring with a pipeline or many clients.** Writes batched in one event-loop pass
  share one fsync, which hides the cost a single synchronous writer pays.
- **Choosing `always` because it sounds safest.** It protects against a failure the
  requirements accept, at a price in latency on every write.

## Try it

Run the starter and look at the three numbers. Then make the measurement honest and run
it again.

### What to look for

On this lab, one writer through the tap manages a few thousand orders a second with
`everysec` or `no` and roughly half to two thirds of that with `always`; the ratio depends
on the disk, so expect a different number on a laptop SSD or a network volume. The
recommendation should follow from the requirements, not from the fastest number.
