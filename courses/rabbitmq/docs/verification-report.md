# Verification report: RabbitMQ Lab (RabbitMQ 3.13.7, classic mirrored queues, pika)

## Run

- **Date:** 2026-12-11
- **Commit:** branch `ccr-2b373d60-r3png0` (see `git log`; this report is committed with the last fixes it lists)
- **Components enabled:** rmq1, rmq2, rmq3 (RabbitMQ 3.13.7-management, `ha-mode: exactly 2`, `pause_minority`), lab, runner, controller (Docker socket: node faults, sandboxes, PerfTest), pipeline services (orders, billing, shipping, email, reporting), VictoriaMetrics, Grafana. Auth mode open (no sign-in).
- **Machine:** 4 vCPU Intel Xeon @ 2.30GHz, 15 GiB RAM, Linux 6.18, Docker Compose

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `lint_lessons.py plugins/lessons --adapter course/adapter.md`, `check_sources.py --repo . plugins/lessons`, `coverage.py course/concept-map.md course/outline.md --lessons plugins/lessons`, `lint_artifacts.py course/` | PASS: 84 lessons, 0 warnings; 81 cited paths and 95 non-file citations; 77/87 concepts taught, 10 deliberate gaps; 7 artifacts |
| Lessons | `python3 scripts/test_lessons.py` | 64/64 non-drill lessons pass (28 code, 1 config, 20 task, 6 query, 9 quiz); 49/49 starters and fresh workspaces fail at least one check |
| Quiz facts | `check_sources.py` plus the quiz answer keys in `test_lessons.py` | 9/9 quiz answer keys accepted; every lesson cites its sources, facts measured in this lab are in `course/evidence/` |
| Incidents | `python3 scripts/test_incidents.py` | 8/8 evidence during fault, 8/8 fail when healthy, every listed wrong answer rejected (full suite rerun after the reset fix: 8/8) |
| Experiments | `python3 scripts/test_experiments.py` | 12/12 ran to the end with samples in every phase; 8/8 outcomes as expected; every ratio landed inside one option (all 12 rerun after the reset fix) |
| Platform tests | `cd server && python -m pytest -q tests` | 22 passed |
| Packaging | `docker compose build lab && docker compose up -d` | PASS (image `rabbitmq-lab:local`, web built with bun, `bunx tsc --noEmit` clean) |
| Air gap | not run | see Not verified |

## Lessons

| Lesson | Solution | Starter | Notes |
|---|---|---|---|
| amqp/first-message | PASS | FAILS as expected (starter) | code |
| amqp/exchanges-and-bindings | PASS | FAILS as expected (starter) | code |
| amqp/topic-routing | PASS | FAILS as expected (starter) | code |
| amqp/fanout-and-headers | PASS | FAILS as expected (starter) | code |
| amqp/message-properties | PASS | FAILS as expected (starter) | code |
| amqp/connections-and-channels | PASS | FAILS as expected (starter) | code |
| amqp/permissions | PASS | FAILS as expected (fresh workspace) | task |
| amqp/choosing-exchanges | PASS (answer key accepted) | n/a | quiz |
| amqp/manual-acks | PASS | FAILS as expected (starter) | code |
| amqp/prefetch | PASS | FAILS as expected (starter) | code |
| amqp/nack-and-requeue | PASS | FAILS as expected (starter) | code |
| amqp/redelivery | PASS (answer key accepted) | n/a | quiz |
| amqp/publisher-confirms | PASS | FAILS as expected (starter) | code |
| amqp/persistence | PASS | FAILS as expected (starter) | code |
| amqp/unroutable | PASS | FAILS as expected (starter) | code |
| amqp/declare-and-channel-errors | PASS | FAILS as expected (starter) | code |
| reliability/dead-letter-exchange | PASS | FAILS as expected (starter) | code |
| reliability/ttl | PASS | FAILS as expected (starter) | code |
| reliability/max-length | PASS | FAILS as expected (starter) | code |
| reliability/policies-vs-arguments | PASS | FAILS as expected (fresh workspace) | task |
| reliability/poison-messages | PASS | FAILS as expected (starter) | code |
| reliability/delayed-retries | PASS | FAILS as expected (starter) | code |
| reliability/idempotent-consumers | PASS | FAILS as expected (starter) | code |
| reliability/consumer-timeout | PASS | FAILS as expected (starter) | code |
| reliability/client-recovery | PASS | FAILS as expected (starter) | code |
| reliability/single-active-consumer | PASS | FAILS as expected (starter) | code |
| reliability/guarantees | PASS (answer key accepted) | n/a | quiz |
| classic-queues/storage-and-paging | PASS | FAILS as expected (fresh workspace) | task |
| classic-queues/sharding | PASS | FAILS as expected (starter) | code |
| classic-queues/long-queues | PASS (solution query) | n/a | query |
| classic-queues/mirroring-policy | PASS | FAILS as expected (fresh workspace) | task |
| classic-queues/mirror-sync | PASS | FAILS as expected (fresh workspace) | task |
| classic-queues/leader-placement | PASS | FAILS as expected (fresh workspace) | task |
| operations/cluster-formation | PASS | FAILS as expected (fresh workspace) | task |
| operations/cli-inspection | PASS | FAILS as expected (fresh workspace) | task |
| operations/what-is-replicated | PASS (answer key accepted) | n/a | quiz |
| operations/node-wont-join | PASS | FAILS as expected (fresh workspace) | task |
| operations/health-checks | PASS | FAILS as expected (fresh workspace) | task |
| operations/memory-watermark | PASS | FAILS as expected (starter) | config |
| operations/memory-breakdown | PASS | FAILS as expected (fresh workspace) | task |
| operations/file-descriptors | PASS (answer key accepted) | n/a | quiz |
| operations/heartbeats | PASS | FAILS as expected (starter) | code |
| operations/feature-flags | PASS | FAILS as expected (fresh workspace) | task |
| operations/definitions | PASS | FAILS as expected (fresh workspace) | task |
| operations/drain-and-restart | PASS | FAILS as expected (fresh workspace) | task |
| operations/rolling-upgrade | PASS | FAILS as expected (fresh workspace) | task; uses the new `lab upgrade` verb |
| operations/whats-different-in-4 | PASS | FAILS as expected (fresh workspace) | task |
| operations/migrating-to-quorum | PASS | FAILS as expected (fresh workspace) | task |
| observing/prometheus-endpoints | PASS (solution query) | n/a | query |
| observing/message-rates | PASS (solution query) | n/a | query |
| observing/queue-health | PASS (solution query) | n/a | query |
| observing/node-health | PASS (solution query) | n/a | query |
| observing/logs | PASS (answer key accepted) | n/a | quiz |
| observing/silent-drops | PASS (solution query) | n/a | query; rerun with the lesson's scenario applied |
| observing/management-stats | PASS (answer key accepted) | n/a | quiz |
| observing/dashboard | PASS | FAILS as expected (Verify on a clean Grafana) | task; rerun: Grafana objects built, verified, deleted |
| observing/alerts | PASS | FAILS as expected (Verify on a clean Grafana) | task; rerun: Grafana objects built, verified, deleted |
| scale/perf-test | PASS | FAILS as expected (fresh workspace) | task |
| scale/confirm-windows | PASS | FAILS as expected (starter) | code |
| scale/prefetch-and-acks | PASS | FAILS as expected (starter) | code |
| scale/connection-churn | PASS | FAILS as expected (starter) | code |
| scale/channel-leaks | PASS | FAILS as expected (starter) | code |
| scale/spreading-connections | PASS (answer key accepted) | n/a | quiz |
| scale/capacity-plan | PASS (answer key accepted) | n/a | quiz |

Experiments and incidents are listed in their own tables below.

## Incidents

Each drill was applied directly by `scripts/test_incidents.py`: reset, 40 orders/s, settle for the longest window in the solution query plus 120 s, sample the evidence on a healthy pipeline, then apply the timeline (steps before the fault, the fault after its own `after` delay, later steps), wait 90 s and sample again. The start-time question is graded by the lab against the recorded fault time (±60 s); the script does not answer it.

| Incident | Fault applied | Evidence during fault | Evidence when healthy | Start-time answer |
|---|---|---|---|---|
| incidents/poison-pill | billing `poison_every: 40`, `on_error: requeue` | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/publishers-hang | shipping `slow_ms: 250` until the backlog trips rmq3's memory alarm | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/missing-emails | orders `routing_key: order.created.v2.{region}` | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/backlog-wont-drain | shipping `hoarder: true`, `workers: 4` | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/hot-node | orders `connection_per_publish: true` on rmq1 | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/lost-after-patch | transient publishes, billing left out of the mirroring policy, billing paused 120 s, then rmq2 restarted | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/periodic-reconnects | `consumer_timeout_ms: 5000` on every node, billing `slow_ms: 600` | PASS | FAILS as expected | recorded fault time, ±60 s |
| incidents/minute-of-not-found | rmq3 disconnected from the cluster network | PASS | FAILS as expected | recorded fault time, ±60 s |

## Experiments

| Experiment | Outcome | Measured |
|---|---|---|
| classic-queues/home-node | held | publish rate 40.0 → 33.5 → 38.1 msg/s |
| classic-queues/one-queue-one-core | ratio: same | 4 queues vs 1: 0.97× and 1.13× in two runs (CPU-bound on this 4-core host; the explanation now says so) |
| classic-queues/failover | held | 40.0 msg/s throughout |
| classic-queues/promotion | rejected | billing 17.9 → 3.0 → 40.5 orders/s (unsynchronised mirror not promoted; recovers when rmq2 returns) |
| classic-queues/mirroring-cost | ratio: some, lower | `exactly 2` 0.55× to 0.63× of unmirrored; `all` 0.81× to 0.82× of `exactly 2` (three runs) |
| operations/partitions | rejected | 40 → 17.0 → 40 msg/s: publishing on rmq1 stopped for about 60 s until rmq3 was declared down (the lesson now teaches this) |
| operations/memory-alarm | rejected | 40 → 14.3 → 24.3 msg/s |
| operations/disk-alarm | rejected | 40 → 14.1 → 24.1 msg/s |
| observing/scrape-cost | ratio: lots | scrape time 29.7× and 23.9× with many queues |
| scale/credit-flow | rejected | 4 publishers asking for 100,000 msg/s into one queue: about 30,000 msg/s accepted (credit flow throttles them) |
| scale/message-size | ratio: fifth | 100 KB vs 1 KB messages: 0.19× to 0.23× messages/s in three runs (bands moved off 0.2) |
| scale/backlog-headroom | held | 0.52 → 0.65 → 0.75 |

## Failures found and fixed

| What failed | Cause | Fix |
|---|---|---|
| incidents/poison-pill: redelivery evidence read 0 | RabbitMQ 3.13.7: a classic queue that held transient messages when its node restarted never sets `redelivered` again on requeue (versions 1 and 2, mirrored or not). The previous drill (lost-after-patch) left `billing` in that state. Reproduced in a scratch vhost, `course/evidence/redelivered_after_recovery.out` | pipeline reset recreates every consumer queue the previous drill left unmirrored; the lesson warns not to alert on the redelivered flag alone. No check loosened |
| incidents/lost-after-patch: gap too small, then present before the fault | the test applied the fault after a fixed 20 s, ignoring the step's `after`; a 100-message threshold was inside normal noise between billing and email | harness honours the fault step's delay; billing pauses 120 s and the evidence expects a gap over 1000 (about 4800 lost in practice); settle time +120 s |
| incidents: evidence polluted by the previous drill | rate windows still held the last fault | settle for the longest window in the solution before the baseline |
| incidents: faults leaking between drills | scenario reset skipped the orders service (role loadgen) | reset posts `{"reset": true}` to every service |
| incidents/periodic-reconnects: no numbers | `consumer_timeout` set with `set_env` only applies to new channels | the fault also closes the pipeline vhost's connections |
| leaders left on the wrong node after drills | failover moves queue leaders and nothing moves them home | reset runs `restore_leaders()` (temporary priority-10 policy pinning the home node) |
| operations/partitions: outcome rejected, lesson said held | publisher confirms for queues led by rmq3 stall until `net_ticktime` declares it gone | lesson rewritten around the stall; expected outcome is now rejected |
| scale/message-size, classic-queues/mirroring-cost: measured ratio on a band edge | bands at 0.2 and 0.5 | bands moved so the measured value sits inside one |
| classic-queues/one-queue-one-core | 0.97× contradicted the explanation | explanation covers CPU-bound hosts |
| operations/rolling-upgrade | no way to change a node's image | `lab upgrade <node> <image>` in sandboxes (3.x management images only) |
| observing/dashboard, observing/alerts: "nothing to do" | backend checks are graded by Verify, which the harness didn't call | harness builds the objects in Grafana, verifies, deletes them |
| observing/silent-drops | harness ran the query without the lesson's scenario | harness applies the scenario and waits for the rate window |
| pipeline queues deleted between experiments | the reset recreated unmirrored queues while the previous experiment's stopped node was still down; the re-declare on that node failed and the error was ignored, so `shipping` and later `billing` stayed deleted (it also made partitions flip between held and rejected) | reset waits until all three nodes run, checks every management response with retries, re-declares the whole topology, then moves leaders home; the four node-fault experiments and the incident suite were rerun afterwards |
| `email` and `reporting` unresponsive after the host was killed twice | classic mirrored queues whose nodes all stopped uncleanly came back with hung leader processes: every operation timed out, `list_queues` omitted them, and delete and re-declare did nothing | not a course bug. Fixed with an orderly full-cluster restart (stop rmq3, rmq2, then rmq1; start rmq1 first), then a reset to move leaders home. Worth knowing for the team's VMs: an unclean stop of the whole cluster can leave mirrored queues like this |
| sandboxes leaking | no expiry; delete failed on attached networks and left volumes | reaper every 120 s (idle 20 min, orphaned 10 min); delete reloads, disconnects, removes network and volumes |
| firehose tracer dropped | `close_connections` closed the lab's own connection | skips the lab user |
| console check crashed with no hits | indexed `hits[-1]` | guarded |
| `# may fail` lines | suffix sent to the shell | stripped before sending |
| query editor placeholder | OpenTelemetry metric | RabbitMQ metric |
| 3 citations | pointed at `.erl` sources not shipped in 3.13.7 | cite the `.beam` files; pika cited as documentation |
| unit tests | inherited OpenTelemetry check tests | 15 RabbitMQ check tests (22 in all) |

## Not verified

| Item | Why not | How to verify |
|---|---|---|
| Air-gapped install | no offline host in this environment | `docker save` the images, load on a host with no network, `docker compose up`, run `scripts/test_lessons.py` |
| Sign-in and admin screens | the lab ran in open auth mode | set `RABBIT_LAB_AUTH`, run the UI review and `test_lessons.py` with `LAB_USER`/`LAB_PASSWORD` |
| Incident start-time questions | the script applies faults directly instead of through the drill clock | start each drill in the UI and answer the time question |
| Deleted queues in the broker inspector | the event store keeps only the last snapshot, so a queue deleted during a run is missing from the inspector | known gap; checks use broker events and are unaffected |
| Event arguments | some broker event arguments arrive as raw Erlang terms | known gap; no check reads them |
| `during` windows | timed from when the watcher starts, not from the program start | known gap; affects only the first second of a run |
| Policy field lag | a policy change can take a few seconds to appear on a queue | checks poll; a learner may need to press Check twice |
| Hot reload | a newly added lesson folder is sometimes missed until `docker compose restart lab` | restart lab after adding lessons |
| Sandbox snapshot | the sandbox inspector lacks queues and policies | use the console |
| File-descriptor limits | containers run with Docker's default ulimit, not a production value | the file-descriptors lesson reads the real limit, whatever it is |
