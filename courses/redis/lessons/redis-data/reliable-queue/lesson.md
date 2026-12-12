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

A list makes a simple work queue: producers `LPUSH jobs email:7`, workers `RPOP jobs`
(or `BRPOP jobs 5`, which waits for a job instead of polling). It works until a worker
dies halfway through a job: an out-of-memory kill, a deploy, a crashed node. The pop
already removed the job from Redis, the only copy was in the dead process, and nobody
notices that one customer never got their confirmation.

From the evidence run (`docs/evidence/extras.out`):

```text
after RPOP and a crash: jobs / processing: (['email:1'], [])
after LMOVE and a crash: jobs / processing (the job can be recovered): ([], ['email:1'])
```

### A processing list

`LMOVE source destination RIGHT LEFT` pops from one list and pushes onto another **in
one atomic command**. The job is never in neither list:

```text
jobs               jobs:processing
[e:9 e:8 e:7] --LMOVE--> [e:7]        worker sends e:7
[e:9 e:8]                [e:7] --LREM--> []    done
```

1. Take: `job = r.lmove("jobs", "jobs:processing", "RIGHT", "LEFT")`.
2. Work.
3. Acknowledge: `r.lrem("jobs:processing", 1, job)` removes it from the processing list.
4. Recover: when a worker starts, anything in the processing list belongs to a worker
   that died. Move it back to the queue (`LMOVE jobs:processing jobs RIGHT RIGHT`, in a
   loop) and it runs again.

`BLMOVE` is the blocking form, for workers that wait for jobs. `RPOPLPUSH` is the older
name for the same move.

This gives **at-least-once** delivery: a job can run twice, when a worker dies after the
work but before the LREM. Make the work safe to repeat (an idempotency key, a check
before sending). With several workers sharing one processing list, a starting worker
can't tell a dead worker's jobs from a live one's; give each worker its own processing
list, or keep the time each job was taken and recover only old ones. Streams with
consumer groups (later in this track) track all of this for you.

## Common traps

- **LMOVE without LREM.** The processing list grows for ever and every restart re-runs
  every job.
- **Recovering into the wrong end.** Pushed onto the end the worker doesn't pop from,
  the job waits behind the whole queue (or, for some designs, is never seen).

## Try it

Before the run, `jobs` holds 20 jobs. The supervisor in `main.py` starts a worker, which
is killed while sending `email:12`, then starts a second one. Change `worker` and
`recover` so that all 20 emails are sent and both lists are empty at the end. Leave
`mailer.py` and the supervisor as they are.

### What to look for

The starter ends with 19 of 20 emails sent and nothing left anywhere. Yours ends with 20,
and the Commands tab shows the second worker moving `email:12` back before taking new
jobs.
