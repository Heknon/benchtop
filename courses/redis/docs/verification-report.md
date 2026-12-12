# Verification report: Redis (Redis 8.2.13, redis-py 8.2)

## Run

- **Date:** 2026-12-12
- **Commit:** branch `claude/upbeat-hopper-evxj7u` (see `git log`; this report is committed with the last fixes it lists)
- **Components enabled:** API with the `redis` engine; redislab embedded (real `redis-server` and `redis-sentinel` 8.2.13 processes per run, a RESP tap in front of each node; topologies standalone, replicated, Sentinel, Cluster of 3+3, two sites); the gigtix scenario (7 services, their own Sentinel-managed Redis and exporter); VictoriaMetrics v1.106.1 scraping gigtix every 15 s. Auth: accounts for the suites, open for the UI review.
- **Machine:** 4 vCPU, 15 GiB RAM, Linux 6.18, Docker 29.9 (Compose and the image build), Helm 3.16.2 run from a container

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `lint_lessons.py courses/redis`, `check_sources.py courses/redis --repo courses/redis`, `coverage.py courses/redis`, `lint_artifacts.py courses/redis/docs/ui-review.md`, `python3 -m benchtop validate` | PASS: 67 lessons, 0 warnings; 487 cited paths and 16 non-file citations; 73/79 concepts taught, 6 deliberate gaps; all courses valid |
| Lessons | `python3 scripts/test_lessons.py` | 60/60 gradable lessons pass (52 code, 1 config, 7 quiz) in 428 s; 53/53 starters fail at least one check; 7/7 quiz keys accepted and a wrong option rejected |
| Mistakes | `python3 scripts/test_mistakes.py` | 207 cases in 893 s: 154/154 mistakes fail with a message that names them, 53/53 alternatives pass; every code and config lesson has 2–4 mistakes and one alternative |
| Quiz facts | quiz keys in `test_lessons.py`; facts measured in `docs/evidence/*.py` (output in `*.out`) and cited per lesson | 7/7 keys accepted; every lesson's sources resolve (`check_sources.py`) |
| Incidents | `python3 scripts/test_incidents.py` | 7 PASS, 0 failing (about 85 min, against live gigtix and VictoriaMetrics) |
| Experiments | none | the course has no experiment lessons |
| Multi-user | `PARALLEL=2 scripts/test_lessons.py redis-foundations redis-scale/failover redis-multisite/active-locks`; a second account reading the first's run | 22/22 runs graded correctly with two learners at once (56 s); the other account gets 404 for the run and its event stream |
| Platform tests | `cd server && python3 -m pytest -q tests` | 140 passed (15 new in `tests/test_redis_engine.py`: matching, counts, command filters and their messages, round trips, events, report and output checks, tap argument masking, console refusals and both XPENDING forms against a real redis-server) |
| Packaging | `docker build --no-cache .`; the image run with `BENCHTOP_COURSES=redis`; `helm lint`, `helm template` (all on, `courses.redis.gigtix.enabled=false`) | PASS: image built from clean (base images from mirror.gcr.io, Docker Hub rate-limited); first-keys (standalone), slots (cluster) and active-locks (two sites) pass in the image; chart lints, renders 84 objects with `redislab` and `gigtix`, and drops `gigtix` when disabled |
| Air gap | the image with `--network none`, six lessons run inside it | PASS: first-keys, streams, seat-lock, failover (Sentinel), active-locks (sites) and the scale quiz; an outbound request from the container fails name resolution |
| Offline scripts | `unshare -rn bash -c 'lo_up.py && lint_lessons && check_sources && coverage && validate && pytest tests/test_redis_engine.py'` | PASS, same results as online |
| UI | `screenshots.py`, `scripts/ui_states.js`, `scripts/ui_races.js` | see `docs/ui-review.md`: 0 overflow in 90 + 32 screenshots, no page errors, 5/5 race tests on three consecutive runs |

## Lessons

Solution and starter, from the final full run (`test_lessons.py`, 428 s).

| Lesson | Kind | Solution | Starter |
|---|---|---|---|
| redis-foundations/first-keys | code | PASS | FAILS as expected: `greeting` holds `hello, redis`; `visits` was counted up to 3 with INCR |
| redis-foundations/expiry | code | PASS | FAILS as expected: Every session expires in 30 minutes; Your report shows what TTL returns for each case |
| redis-foundations/lost-ttl | code | PASS | FAILS as expected: Every cached page still expires within 5 minutes |
| redis-foundations/types | code | PASS | FAILS as expected: No command got a WRONGTYPE error; The five profiles are still hashes |
| redis-foundations/finding-keys | code | PASS | FAILS as expected: The program never sent KEYS; No command from this run took more than 5 ms |
| redis-foundations/shared-client | code | PASS | FAILS as expected: 100 requests used at most 10 connections |
| redis-foundations/round-trips | code | PASS | FAILS as expected: The page's reads took at most 10 round trips; The program finished within 1 s |
| redis-foundations/race | code | PASS | FAILS as expected: `tickets; The counter is never overwritten with a value computed in Python |
| redis-foundations/quiz | quiz | PASS | key accepted, a wrong option rejected |
| redis-data/hashes | code | PASS | FAILS as expected: The three events are hashes that don't expire; Event 2 has its venue as a field |
| redis-data/leaderboard | code | PASS | FAILS as expected: `trending` is a sorted set; Every viewed event is in the ranking |
| redis-data/reliable-queue | code | PASS | FAILS as expected: All 20 confirmation emails were sent; Jobs were taken with an atomic move |
| redis-data/streams | code | PASS | FAILS as expected: `orders` keeps about the last 1000 orders; Every order was appended with a cap on the stream |
| redis-data/consumer-groups | code | PASS | FAILS as expected: 200 orders, 200 emails; Group `mailer` has nothing pending |
| redis-data/stuck-entries | code | PASS | FAILS as expected: Group `mailer` has nothing pending at the end; The worker claimed idle entries |
| redis-data/events | code | PASS | FAILS as expected: Every one of the 100 paid orders was notified; No customer was notified twice |
| redis-data/json-search | code | PASS | FAILS as expected: The 12 gigs are JSON documents; Seats are numbers inside the documents |
| redis-data/approximate | code | PASS | FAILS as expected: `visitors; Visitors were counted with PFCOUNT |
| redis-data/quiz | quiz | PASS | key accepted, a wrong option rejected |
| redis-patterns/cache-aside | code | PASS | FAILS as expected: The database was asked once per event, 11 queries for 57 page reads; 11 `cache |
| redis-patterns/stampede | code | PASS | FAILS as expected: The database answered about one query per expired page (at most 50 in all); Pages cached together expire at least 1 s apart |
| redis-patterns/invalidation | code | PASS | FAILS as expected: After the race, `cache; Visitors after the update are shown 55 |
| redis-patterns/client-cache | code | PASS | FAILS as expected: The title was fetched from Redis at most 5 times for 400 page views; The reader asked Redis to track the keys it caches |
| redis-patterns/seat-lock | code | PASS | FAILS as expected: B7; Every hold expires by itself, including Z's abandoned hold on C3 |
| redis-patterns/rate-limiter | code | PASS | FAILS as expected: Every limiter key expires, even the one whose request died halfway; u1 isn't locked out a window later (5 of 5 allowed) |
| redis-patterns/expired-lock | code | PASS | FAILS as expected: Five seats, five orders in `orders`; Seat A3 belongs to buyer B, the buyer who held it last |
| redis-patterns/idempotent | code | PASS | FAILS as expected: 20 requests, 20 orders in `orders`; Each request id is remembered under `request |
| redis-patterns/transactions | code | PASS | FAILS as expected: `stock; `sold |
| redis-patterns/optimistic | code | PASS | FAILS as expected: `tickets; `tickets |
| redis-patterns/lua | code | PASS | FAILS as expected: All 100 seats were taken; `buyers |
| redis-patterns/busy-script | code | PASS | FAILS as expected: The web client never got a BUSY reply; No script ran for 50 ms or more |
| redis-patterns/quiz | quiz | PASS | key accepted, a wrong option rejected |
| redis-production/sizing | code | PASS | FAILS as expected: Your report gives what one session costs in Redis; Your report projects a million sessions, in MB |
| redis-production/eviction | config | PASS | FAILS as expected: The policy you chose is in effect; All 2,000 sessions are still there after the cache flood |
| redis-production/full | code | PASS | FAILS as expected: All 600 requests got an answer; Page views kept reading sessions while writes were refused |
| redis-production/big-keys | code | PASS | FAILS as expected: Nothing your job sent was slow enough for SLOWLOG (10 ms); The exports were found without KEYS |
| redis-production/restart | code | PASS | FAILS as expected: Every order Redis acknowledged is still there after the restart; The persistence you chose is still on after the restart |
| redis-production/aof | code | PASS | FAILS as expected: The measurement shows what `always` costs; The server runs with an append-only file |
| redis-production/durability-quiz | quiz | PASS | key accepted, a wrong option rejected |
| redis-production/timeouts | code | PASS | FAILS as expected: Each of the 20 payments was charged once |
| redis-production/pools | code | PASS | FAILS as expected: All 200 requests succeeded; `views |
| redis-production/acl | code | PASS | FAILS as expected: `gigtix-web` is refused when it reads an order; `gigtix-web` is refused FLUSHALL |
| redis-scale/replicas | code | PASS | FAILS as expected: All 20 confirmation pages show the name the user just saved; No confirmation page shows the old name |
| redis-scale/wait | code | PASS | FAILS as expected: Your program sent WAIT after every payment (60); The payments WAIT could not confirm are flagged for review |
| redis-scale/sentinel-client | code | PASS | FAILS as expected: Your program asked a Sentinel for the addresses; All 300 reads went to a replica |
| redis-scale/failover | code | PASS | FAILS as expected: Sentinel promoted a replica; Your writes resumed on the new primary |
| redis-scale/split-brain | code | PASS | FAILS as expected: The cut-off primary refused writes instead of accepting them; Every server refuses writes when it has no replica (`min-replicas-to-write` at least 1) |
| redis-scale/slots | code | PASS | FAILS as expected: 1,000 `user; Writes reached node-1 (slots 0-5460) |
| redis-scale/hash-tags | code | PASS | FAILS as expected: All 300 cart transactions ran (EXEC succeeded); 300 cart item hashes are stored |
| redis-scale/cluster-scripts | code | PASS | FAILS as expected: The batch stored view counts for all 100 pages; `views |
| redis-scale/redirects | code | PASS | FAILS as expected: Every read returned its item (your report says `errors; Your program followed ASK redirects (ASKING on the importing node) |
| redis-scale/shard-down | code | PASS | FAILS as expected: node-5 took over node-2's slots; Every user on node-1's slots was stored (160 of 160) |
| redis-scale/quiz | quiz | PASS | key accepted, a wrong option rejected |
| redis-multisite/two-sites | code | PASS | FAILS as expected: Page reads were served by site B's replica; No page read crossed the WAN |
| redis-multisite/lose-a-region | code | PASS | FAILS as expected: Site B was promoted and accepts writes; `kept` is the number of those payments site B has |
| redis-multisite/client-failover | code | PASS | FAILS as expected: Your client health-checked site B before it needed it; Orders were written to site B after site A died |
| redis-multisite/active-locks | code | PASS | FAILS as expected: Each of the 40 seats is booked exactly once (40 `booked; Your report says no seat was booked twice |
| redis-multisite/counters | code | PASS | FAILS as expected: Site A's total counts every sale in both sites; Site B's total counts every sale in both sites |
| redis-multisite/redlock | quiz | PASS | key accepted, a wrong option rejected |
| redis-multisite/topology | quiz | PASS | key accepted, a wrong option rejected |
| redis-incidents/logged-out | incident | PASS | n/a (see Incidents) |
| redis-incidents/stampede | incident | PASS | n/a (see Incidents) |
| redis-incidents/double-booked | incident | PASS | n/a (see Incidents) |
| redis-incidents/stuck-orders | incident | PASS | n/a (see Incidents) |
| redis-incidents/latency-spikes | incident | PASS | n/a (see Incidents) |
| redis-incidents/lost-bookings | incident | PASS | n/a (see Incidents) |
| redis-incidents/double-charged | incident | PASS | n/a (see Incidents) |

## Incidents

Each incident was played through the platform: Start; the evidence query graded before the fault (must fail); the observed fault time answered (the time Start was pressed must be rejected); every multiple-choice key accepted and every distractor rejected; the known-good evidence query accepted from live VictoriaMetrics data; each wrong-method query rejected; then Stop, which resets gigtix.

| Incident | Fault after Start | Evidence accepted after fault | Pre-fault evidence, Start time, distractors, wrong queries | Result |
|---|---|---|---|---|
| lost-bookings | 183 s | 120 s | all rejected | PASS |
| stampede | 173 s | 170 s | all rejected | PASS |
| logged-out | 353 s | 240 s | all rejected | PASS |
| double-booked | 362 s | 120 s | all rejected | PASS |
| stuck-orders | 296 s | 200 s | all rejected | PASS |
| latency-spikes | 176 s | 150 s | all rejected | PASS |
| double-charged | 330 s | 120 s | all rejected | PASS |

The runner waits for the previous fault to leave each incident's query window before starting the next, so one incident's fault never counts as another's evidence. An earlier run (before `reset_loadgen`) also passed 7/7.

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| failover: no evidence that a replica took over | the lab never recorded a promotion | a role watcher (every 0.5 s, Sentinel and Cluster) records a `promoted` event; failover checks it. Scale pack rerun |
| active-locks: checks ran before the last cross-site writes landed | collection did not wait for the WAN delay | collection waits `delay_ms + 0.5 s` when sites sync. Multisite pack rerun |
| active-active conflicts over-counted | the sync agent's echo filter was per key, not per write, and counted conflicts the destination never wrote | per-key echo list; a conflict needs a local write at the destination. Multisite pack rerun |
| commands fail text said "sent no SET" when the SETs went to another node | the message ignored node and err filters | the message names the node or error filter and says where the commands went. All packs rerun |
| MOVED replies not detected | redis-py strips the `MOVED` prefix | match `MovedError`/`AskError` by type |
| cluster creation stalled | a `cluster-replica-no-failover` node made the "fail" text match | match `fail` as a word |
| runs failed to start threads | glibc arenas under the run's address-space limit | `MALLOC_ARENA_MAX=2` on every run |
| `args` filters missed later arguments | the tap kept only four arguments | eight arguments |
| report `{}` expectations, `~` on `err` | edge cases in `_subset` and the err regex | fixed; unit tests added |
| gigtix: checkout retries with no fault, 8 s pages after a reset | the ledger audit borrowed checkout's 0.5 s client; the web reset flushed every page under traffic | the audit has its own client; the reset rewrites pages in place. Incident suite rerun |
| web faults survived the end of an incident | the course did not reset the load generator | `scenario.reset_loadgen: true`. Incident suite rerun |
| console: `XPENDING key group - + 10` failed | redis-py parsed the range form as the summary | `parse_detail=True` for the range form; unit test |
| 18 realistic mistakes passed (first-keys EXISTS-then-SET, json-search read-modify-write, reliable-queue RPOP+LPUSH, streams uncapped, busy-script raised threshold, stampede lock with no TTL, rate-limiter first-request window, big-keys KEYS, failover and split-brain dropping failed writes, and more) | checks did not observe the mistake | checks added or tightened (none loosened except approximate, which now also accepts `BF.INSERT`, and rate-limiter `u2_allowed` from exactly 10 to at least 10, still capped by at most 10 in any window). Each lesson's solution and starter rerun |
| stampede solution failed 2 runs in 3 (51 queries, limit 50) | a reader took the lock just after the previous holder refilled the cache | the solution re-reads the cache after taking the lock (40 queries every run); added as a trap and to the hint |
| shard-down solution failed 1 run in 4 (16 writes on node-5, at least 20) | promotion at 8–9 s left about 2 s of writes | promotion at 6–7 s. Measured: solution 10.9 s, stalling mistakes 15.0–16.4 s; the stall limit went from 14.5 s to 13 s (tighter) |
| UI: "All goals met" flashed for a queued rerun; status showed the old run after Run | see `docs/ui-review.md` | fixed; race tests rerun three times |

**Rerun after the last shared changes:** the full lesson suite and the full mistake suite ran after every lesson and engine change above; the incident suite ran after `reset_loadgen` and the console change; the UI matrix, after-run states and race tests ran after the last web change.

## Not verified

| Item | Why not | How to verify |
|---|---|---|
| OpenShift install | no cluster in this environment; the chart was linted and rendered, not installed | `helm install` with a random UID, then run `redis-foundations/first-keys` through the Route |
| CI | the repository has no CI configuration | run `test_lessons.py`, `test_mistakes.py`, `test_incidents.py` (needs gigtix and VictoriaMetrics), `pytest` and the image build in the CI system of the deployment; the scripts take `LAB_URL`, `LAB_USER`, `LAB_PASSWORD` |
| Lesson fault TTL | Redis lessons never change the shared scenario: every run gets its own servers. Incidents change gigtix and are reset when they end | n/a |
| Four mistakes the lab cannot trigger | idempotent write-then-mark, rate-limiter TTL only on the first request, expired-lock check-then-act in Python, client-failover with default 5 s timeouts: the fixed fault timing never hits the race window (the last needs a network cut, not a kill) | change the lessons' faults to hit the window, then add the cases |
| race lesson: WATCH/MULTI/EXEC | the lesson's `no-set` check refuses any SET to the counter, so the WATCH retry loop (correct, but not the lesson's topic) fails | accepted as a deliberate restriction: the lesson teaches single atomic commands |
| Engine gaps | no hash-field TTL check, no reply or time-window filter on `commands`, report `compare` cannot use MEMORY USAGE, the Cluster bus bypasses the tap (isolate does not partition the bus) | lessons are written around them; see `docs/adapter.md` |
