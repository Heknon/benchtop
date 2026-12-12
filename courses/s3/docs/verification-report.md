# Verification report: S3 & Object Storage (Ceph RGW 19.2.3, boto3)

## Run

- **Date:** 2026-12-12
- **Commit:** branch `claude/zen-ride-dqxihu` (see `git log`; this report is committed with the last fixes it lists)
- **Components enabled:** single-node Ceph 19.2.3 (mon, mgr, osd on memstore, RGW on port 7480; lifecycle debug interval: one day is 10 s), Benchtop API with the S3 engine and its request tap (port 7481), the docshare scenario (uploads, links, thumbnailer, reports, retention), VictoriaMetrics v1.106.1 scraping the tap and docshare. Grafana not running (the dashboard JSON was checked by rendering the Helm chart, not in a browser). Auth mode open.
- **Machine:** 4 vCPU, 15 GiB RAM, Linux 6.18; processes started directly, not in containers
- **SDK:** boto3 1.44.23

## Summary

| Suite | Command | Result |
|---|---|---|
| Static | `lint_lessons.py`, `check_sources.py`, `coverage.py`, `lint_artifacts.py` (tools in `skills/interactive-course-builder/tools/`), `python -m benchtop validate` | PASS: 57 lessons, 0 errors, 0 warnings; 148 cited paths and 13 non-file citations; 52/58 concepts taught, 6 deliberate gaps; 6 artifacts; validate: all courses valid (57 lessons, 8.0 h) |
| Lessons | `verify_all.py`: every code lesson's solution and starter submitted through `POST /api/runs` | 44/44 solutions pass every check; 44/44 starters fail at least one. After the store fix, the 11 lessons that delete, version or expire data were run again: 11/11 |
| Quizzes | `quizcheck.py`: every answer key, and one wrong option, submitted through `POST /api/lessons/{id}/answer` | 49/49 answer keys accepted, a distractor rejected for each (quiz lessons and the option questions of the incidents) |
| Incidents | `faults.py`: each fault applied to docshare, evidence sampled before and 180 s after; `evgrade.py`: each evidence query graded through the API during the fault and on a healthy platform | 6/6 evidence present during the fault and absent before it; 6/6 graded correct during the fault, 6/6 fail when healthy, 6/6 wrong methods rejected |
| Incident, end to end | `e2e.py`: `vanishing-documents` started through `POST /api/lessons/{id}/start`, the start found from the metrics as a learner would, every question answered | start time accepted (an hour off rejected), cause and mechanism accepted; the evidence answer exposed a grading crash, fixed and regraded |
| Platform tests | `cd server && python -m pytest -q tests` | 114 passed |
| Web | `cd web && bun run build` | PASS |
| Helm | `helm lint deploy/helm/benchtop`; `helm template` with all courses, S3 only, S3 off, and each `ci/*.yaml` | PASS |
| Cluster install | not run | see Not verified |

## Failures found and fixed

- `s3-data/retries`: the `retried` check passed for the starter. The S3 check matcher understood `gte`/`lte` but ignored `min`/`max`, so `retries: {min: 5}` matched any number. It now honours both spellings (`server/benchtop/engines/s3/checks.py`, test in `server/tests/test_s3_checks.py`). The starter now fails with "25 times and 0 of those requests were sent again". No other lesson used `min`/`max` outside `count`-style fields.
- Account lessons (`s3-access/identity-policies` and others) failed at setup: RGW refuses account display names with spaces, and the lab's admin user needed the admin flag to read and delete accounts over the Admin Ops API. Display names are now `benchtop-run-<id>-<name>`; `ceph-lab.sh` sets the flag; purging an account no longer aborts the run cleanup if it fails.
- Bucket logging probe: Ceph answers `put_bucket_logging` with 405 or 501 when the feature is off; both now read as unsupported instead of an error.
- Incident option labels containing a comma were split by YAML into extra keys; every label is quoted.
- **Store full after two hours.** RGW waits two hours (`rgw_gc_obj_min_wait`) before freeing deleted and overwritten data; in a memstore OSD that held almost 2 GiB and every write failed with `InsufficientCapacity`. `ceph-lab.sh` now sets one minute (a deleted 100 MiB object was freed 90 s later). A full memstore OSD used about 1.8 times its capacity in RAM, so the Helm default capacity is now 3 GiB under the 6 Gi limit.
- **Incident evidence answers crashed (HTTP 500).** The shared runtime grades quiz queries with the engine's check module and calls `_value_matches` and `_count_ok`; the S3 module had them under other names. Both names are exported now, with a test that the module offers every name the runtime calls.
- **Resets left false evidence behind.** After a lifecycle fault, docshare kept tracking deleted documents for up to 20 minutes: `links` kept getting 404s, and the thumbnailer retried them forever because a deleted object answers 403 to a client without `s3:ListBucket`. A retention reset now forgets documents that are gone, and the thumbnailer retries only documents still tracked.
- **`upload-errors` evidence passed on a healthy platform.** The baseline slowdown sheds a few 503s (0.17 to 0.47 a second); during the fault it is 1.3. The bound is now `gte: 0.9` and `increase()` is rejected (the question asks per second).
- Two incident evidence questions were bounded on one side only. `bill-without-objects` now has an upper bound and rejects `rate()` of the gauge; `growing-bucket` must use both `s3_bucket_versions` and `s3_bucket_objects` and has an upper bound.

## Lessons

| Lesson | Solution | Starter | Kind |
|---|---|---|---|
| s3-access/access-quiz | PASS (answer key accepted) | distractor rejected | quiz |
| s3-access/bucket-policy | PASS (2 s) | FAILS as expected: `peer-reads-reports` | code |
| s3-access/conditions | PASS (2 s) | FAILS as expected: `unencrypted-denied`, `test-unencrypted`, `test-encrypted` | code |
| s3-access/encryption | PASS (2 s) | FAILS as expected: `kms-stored`, `ssec-unreadable` | code |
| s3-access/explicit-deny | PASS (2 s) | FAILS as expected: `peer-reads-shared` | code |
| s3-access/identity-policies | PASS (2 s) | FAILS as expected: `ingest-writes` | code |
| s3-access/list-and-get | PASS (2 s) | FAILS as expected: `peer-lists-reports` | code |
| s3-access/presigned-get | PASS (36 s) | FAILS as expected: `works`, `one-object`, `read-only` | code |
| s3-access/presigned-post | PASS (2 s) | FAILS as expected: `too-big`, `wrong-type`, `cors-app` | code |
| s3-access/presigned-put | PASS (2 s) | FAILS as expected: `wrong-type` | code |
| s3-access/public-by-accident | PASS (2 s) | FAILS as expected: `anon-reports`, `anon-old-exports`, `anon-new-exports` | code |
| s3-access/tenant-prefixes | PASS (2 s) | FAILS as expected: `no-cross-read`, `no-cross-list` | code |
| s3-basics/basics-quiz | PASS (answer key accepted) | distractor rejected | quiz |
| s3-basics/deleting | PASS (11 s) | FAILS as expected: `neighbour`, `others`, `batched` | code |
| s3-basics/endpoints-and-buckets | PASS (2 s) | FAILS as expected: `exports`, `path-style`, `refused` | code |
| s3-basics/errors | PASS (2 s) | FAILS as expected: `forbidden`, `no-bucket`, `no-retry` | code |
| s3-basics/etags-and-conditions | PASS (2 s) | FAILS as expected: `revalidated`, `one-download`, `first-wins` | code |
| s3-basics/first-object | PASS (2 s) | FAILS as expected: `stored`, `one-put`, `read-back` | code |
| s3-basics/keys-not-folders | PASS (2 s) | FAILS as expected: `subfolders`, `files`, `objects` | code |
| s3-basics/metadata | PASS (12 s) | FAILS as expected: `csv-type`, `csv-meta`, `pages-type` | code |
| s3-basics/pagination | PASS (12 s) | FAILS as expected: `count`, `total`, `pages` | code |
| s3-data/abandoned-uploads | PASS (6 s) | FAILS as expected: `aborted-own`, `swept`, `none-open` | code |
| s3-data/checksums | PASS (2 s) | FAILS as expected: `refused`, `not-stored`, `good-stored` | code |
| s3-data/copy-and-rename | PASS (9 s) | FAILS as expected: `metadata`, `copied`, `no-download` | code |
| s3-data/data-quiz | PASS (answer key accepted) | distractor rejected | quiz |
| s3-data/multipart | PASS (2 s) | FAILS as expected: `stored`, `three-parts`, `completed` | code |
| s3-data/parallel-download | PASS (2 s) | FAILS as expected: `ranges`, `parallel`, `no-full` | code |
| s3-data/ranged-reads | PASS (2 s) | FAILS as expected: `ranged`, `no-full`, `bytes` | code |
| s3-data/retries | PASS (26 s) | FAILS as expected: `all-stored`, `retried` | code |
| s3-data/streaming | PASS (6 s) | FAILS as expected: `totals`, `exit` | code |
| s3-data/transfer-manager | PASS (2 s) | FAILS as expected: `parts`, `parallel-up`, `ranged-down` | code |
| s3-design/find-without-listing | PASS (6 s) | FAILS as expected: `listing`, `index` | code |
| s3-design/key-design | PASS (answer key accepted) | distractor rejected | quiz |
| s3-design/know-your-store | PASS (3 s) | FAILS as expected: `report` | code |
| s3-design/layout-quiz | PASS (answer key accepted) | distractor rejected | quiz |
| s3-design/lost-updates | PASS (35 s) | FAILS as expected: `all` | code |
| s3-design/notifications | PASS (2 s) | FAILS as expected: `events` | code |
| s3-design/parallel-uploads | PASS (3 s) | FAILS as expected: `parallel` | code |
| s3-design/small-objects | PASS (5 s) | FAILS as expected: `batches`, `lines`, `right-hour` | code |
| s3-design/throttled-at-scale | PASS (18 s) | FAILS as expected: `stored`, `share` | code |
| s3-versions/abort-rule | PASS (20 s) | FAILS as expected: `no-uploads`, `stats` | code |
| s3-versions/enable-versioning | PASS (2 s) | FAILS as expected: `enabled`, `three`, `first` | code |
| s3-versions/filters | PASS (29 s) | FAILS as expected: `scratch-gone`, `small-logs-gone` | code |
| s3-versions/first-rule | PASS (29 s) | FAILS as expected: `rule`, `expired`, `exit` | code |
| s3-versions/lifecycle-versioned | PASS (33 s) | FAILS as expected: `data-gone`, `markers-gone` | code |
| s3-versions/object-lock | PASS (2 s) | FAILS as expected: `default-retention`, `refused`, `invoices-kept` | code |
| s3-versions/protection-quiz | PASS (answer key accepted) | distractor rejected | quiz |
| s3-versions/rule-review | PASS (answer key accepted) | distractor rejected | quiz |
| s3-versions/transitions | PASS (14 s) | FAILS as expected: `cold`, `readable` | code |
| s3-versions/undelete | PASS (2 s) | FAILS as expected: `restored`, `no-markers` | code |
| s3-versions/version-cost | PASS (5 s) | FAILS as expected: `logs`, `images`, `state` | code |

Incident lessons are in the next table.

## Incidents

Each fault was applied to docshare directly (`faults.py`): set the load, wait 60 s, sample the evidence query on the healthy platform, apply the fault, wait 180 s, sample again, then reset every service. Growing-bucket and upload-errors were measured again after the store fix (their first run hit the full store). `evgrade.py` then graded each evidence query through `POST /api/lessons/{id}/answer` with the fault applied, and again after a reset. The start-time question is graded by the platform against the recorded fault time (±60 s, ±120 s for slow-reports); it was answered end to end for vanishing-documents only.

| Incident | Fault | Evidence before | Evidence after 180 s | Graded during fault | Healthy | Wrong method rejected |
|---|---|---|---|---|---|---|
| vanishing-documents | retention `lifecycle_everything`, `days: 2` | no 404s; 4,175 objects in docshare-docs | `links` 404 at 2.8/s; 137 objects | PASS | FAILS as expected | raw counter |
| bill-without-objects | uploads `orphan_parts` (load 3) | 0 incomplete uploads | 5 in docshare-docs; bytes 23.7 MB → 72.1 MB | PASS | FAILS as expected | `rate()` of the gauge |
| thumbnails-stalled | retention `policy_deny` | no 403s; backlog 0 | `thumbnailer` 403 at 13.6/s | PASS | FAILS as expected (backlog 0 after reset) | raw counter |
| slow-reports | reports `list_everything` | `reports` ListObjectsV2 0.2/s | 1.2/s (bound 0.8) | PASS | FAILS as expected (0.2) | GetObject instead of ListObjectsV2 |
| growing-bucket | retention `versioned_rewrites` | 0 noncurrent versions | 321 in docshare-state (bound 100) | PASS | FAILS as expected | versions without objects |
| upload-errors | uploads `retries: 1`, `slowdown: 0.12` (load 4) | `uploads` 503 at 0.47/s (load 4) | 1.32/s; uploads failing at 0.82/s (bound 0.9) | PASS | FAILS as expected (0.17) | `increase()` |

## Not verified

- **Cluster install.** The chart was linted and rendered (all courses, S3 only, S3 off, every `ci/*.yaml`), not installed. The s3store pod has only run as root; under OpenShift's `restricted-v2` SCC it is untested (see `docs/openshift.md`).
- **Grafana.** Not running here: the `docshare on S3` dashboard JSON was rendered by the chart, not opened. The incident lessons link to it; every evidence query was checked in VictoriaMetrics instead.
- **Start-time answers** for five of the six incidents: the platform grades them from the recorded fault time, the same code path that accepted the vanishing-documents answer.
- **Other S3 stores.** Every lesson ran against Ceph RGW 19.2.3 only; StorageGRID and AWS S3 were not tested.
- **Concurrency of many learners.** Runs are isolated per account and bucket; verification ran one learner at a time.
