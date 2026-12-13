---
title: A queue that survives a crash
summary: A worker pops a job and dies before finishing it, and the job is gone. Move jobs to a processing list with LMOVE and recover them on restart.
kind: code
minutes: 9
stage: failure
concepts: [lists-queues]
assumes: [Objects as hashes]
sources:
- "target/redis/src/t_list.c#lmoveCommand"
- "target/redis/src/t_list.c#blpopCommand"
- "docs/evidence/extras.py"
runtime: {timeout: 30}
redis:
  topology: standalone
  seed:
  - {gen: list, key: jobs, value: "email:{i}", count: 20}
checks:
- id: all-sent
  type: value
  title: All 20 confirmation emails were sent
  key: "emails:sent"
  length: 20
  hint: "Which email is missing? Look at what the first worker was doing when it died."
- id: drained
  type: keys
  title: Nothing is left queued or in progress
  pattern: "jobs*"
  absent: true
- id: lmove
  type: commands
  title: Jobs were taken with an atomic move
  cmd: [LMOVE, BLMOVE, RPOPLPUSH, BRPOPLPUSH]
  args: [jobs]
  count: {min: 1}
  fail: "Jobs were never taken off `jobs` with an atomic move (LMOVE jobs ...): a pop followed by a push leaves a moment when the job exists only in the worker's memory."
  hint: A pop removes the job from Redis before the work is done; the only copy is then in the worker's memory.
- id: exit
  type: exit
  title: The supervisor finished without an error
hints:
- "Run the starter: the supervisor prints how many emails were sent. The first worker died while sending one; where is that job now?"
- "`r.lmove('jobs', 'jobs:processing', 'RIGHT', 'LEFT')` takes the job from the queue and stores it in a second list in one atomic step. Remove it from there when the work is done."
- "On startup, before taking new jobs, move whatever is still in the processing list back to the queue."
---

A Redis list makes a tempting work queue: producers push jobs onto one end with `LPUSH jobs email:7`, and workers pull from the other end with `RPOP jobs` (or `BRPOP jobs 5` to block until work arrives instead of polling).

That works right up until a worker process dies mid-job—an OOM kill, a rolling deploy, or a sudden node reboot. Because `RPOP` already deleted the item from Redis, the only copy of `email:7` lived in that worker's RAM. When the process dies, the job vanishes silently, and one customer never receives their ticket confirmation.

### Moving jobs atomically with a processing list

To survive a crash, a job must stay inside Redis until the worker finishes processing it. You might think of running `RPOP jobs` followed by `LPUSH jobs:processing <job>`, but a crash between those two commands still loses the job.

`LMOVE` eliminates that window by popping from one list and pushing onto another **in a single atomic command**. At no point does the job exist only in worker memory:

```text
RPOP (unsafe):
  jobs [e:9, e:8, e:7] -RPOP-> worker RAM -CRASH-> lost!

LMOVE (safe):
  jobs [e:9, e:8, e:7] -LMOVE-> jobs:processing [e:7]
                                  |  worker sends e:7
                                  +--LREM--> [] (done)
```

The reliable queue lifecycle has four steps:

1. **Take atomically:** `job = r.lmove("jobs", "jobs:processing", "RIGHT", "LEFT")` pops the oldest job from the right of `jobs` and pushes it onto the left of `jobs:processing`.
2. **Do the work:** send the email. If the worker crashes here, `job` is still safely parked in `jobs:processing`.
3. **Acknowledge after success:** `r.lrem("jobs:processing", 1, job)` removes one matching entry from the processing list only after `send()` succeeds.
4. **Recover on startup:** before pulling fresh jobs, a starting worker drains `jobs:processing` back into `jobs` using `LMOVE` in a loop:

```python
while r.lmove("jobs:processing", "jobs", "RIGHT", "RIGHT"):
    pass
```

Notice the two `"RIGHT"` arguments during recovery: workers pop from the `"RIGHT"` of `jobs`, so pushing recovered jobs back onto the `"RIGHT"` puts interrupted work at the front of the line rather than behind the entire queue.

In production daemons that wait for new jobs, use `BLMOVE` (the blocking counterpart to `LMOVE`). You may also see `RPOPLPUSH` and `BRPOPLPUSH` in older codebases; `LMOVE` and `BLMOVE` are their modern replacements.

### At-least-once delivery and multi-worker limits

The processing-list pattern guarantees **at-least-once** delivery, not exactly-once. If a worker crashes *after* calling `send(r, job)` but *before* calling `r.lrem(...)`, the next worker will recover that job and run it a second time. Make downstream work idempotent—for instance, check an idempotency key or record sent IDs before sending.

Also note what happens when you scale beyond one worker: if five live workers share a single `jobs:processing` list, a restarting worker cannot tell which items belong to a dead worker versus a live worker still busy sending an email. You would need either one processing list per worker or timestamps to detect stale jobs. Redis Streams with consumer groups (covered later in this track) track per-consumer pending entries and idle times for you automatically.

## Common traps

- **Calling `RPOP` then `LPUSH` instead of `LMOVE`.** Two separate commands leave a gap where a process crash loses the job completely.
- **Forgetting `LREM` after finishing a job.** The processing list never shrinks, and every restart re-runs every job ever processed.
- **Recovering onto the wrong end of `jobs`.** Moving from `jobs:processing` to the `"LEFT"` of `jobs` sends an interrupted job to the back of the queue instead of retrying it next.

## Try it

Before your code runs, Redis is seeded with 20 jobs (`email:1` through `email:20`) in `jobs`. The supervisor in `main.py` launches a first worker that is hard-killed while sending `email:12`, then launches a second worker to finish the queue.

Right now, `worker()` in `main.py` uses `r.rpop("jobs")` and `recover()` is a no-op, so `email:12` is lost. Update `recover(r)` and `worker()` so that:

1. `worker()` atomically moves each job from `jobs` to `jobs:processing` with `r.lmove`, calls `send(r, job)`, and removes the job from `jobs:processing` with `r.lrem` once sent.
2. `recover(r)` moves any unfinished jobs from `jobs:processing` back to `jobs` on startup.
3. Leave `mailer.py` and the supervisor block at the bottom of `main.py` unchanged.

### What to look for

Run the starter first to see the failure: it ends with `19 of 20 emails sent, 0 queued, 0 in progress` because `email:12` vanished with worker 1. After your fix, the output reports `20 of 20 emails sent, 0 queued, 0 in progress`, and the Commands tab shows worker 2 moving `email:12` back from `jobs:processing` to `jobs` before finishing the rest.

