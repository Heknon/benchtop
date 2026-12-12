# Subject adapter: S3 and object storage on Ceph RGW 19.2.3

How learners interact with the store, what checks read, and which faults the scenario
injects. Engine: `server/benchtop/engines/s3/`.

## Learner outputs

| Lesson kind | Learner submits | Notes |
|---|---|---|
| code | `main.py` (Python 3, boto3), run as `python main.py` | boto3 is configured by the environment the lab sets; a lesson may ship support files next to `main.py` |
| quiz | answers | none: graded from the answer key |
| incident | answers, plus MetricsQL queries for evidence questions | investigated with VictoriaMetrics/Grafana and a read-only S3 console (`aws s3api`-style commands run as an auditor) |

## Execution

- **How:** the platform runner (`server/benchtop/runner.py`) runs `python main.py` in a throwaway
  directory, locally or in the runner service, with the lesson's `runtime.timeout` (default 30 s)
  and memory limit (`runtime.memory_mb`, default 512).
- **Environment:** `AWS_ENDPOINT_URL` (the request tap), `AWS_ACCESS_KEY_ID`,
  `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION=us-east-1`, `AWS_CONFIG_FILE=aws_config`
  (a file the lab writes next to `main.py`: `s3 = addressing_style = path`),
  `AWS_EC2_METADATA_DISABLED=true`; `BUCKET` (the run's main bucket), `BUCKET_<NAME>` for every
  bucket the lesson creates, `BUCKET_PREFIX` (`run-<id>-`, for buckets the program creates),
  `PEER_ACCESS_KEY_ID`/`PEER_SECRET_ACCESS_KEY` and `ACCOUNT_*` when the lesson asks for them,
  `WEBHOOK_URL` for notification lessons, plus the lesson's `runtime.env`.
- **Setup before the run** (front matter `s3:`): users, an IAM account, buckets with versioning,
  object lock, policies, seeded objects (literal, generated or random bytes), open multipart
  uploads, delete markers; tap faults for the run (503 SlowDown).
- **Collect after the run:** wait `s3.wait_days` lab days (10 s each) when the lesson grades
  lifecycle; then run each check's observation against the store.

## Observable state

| Source | How to read it | Latency | Attribution |
|---|---|---|---|
| Objects, versions, uploads, configuration | the S3 API, as the run's owner (direct to RGW, not through the tap) | immediate | buckets `run-<id>-*` |
| Access decisions | the checker attempts operations as the peer, an IAM user, anonymously, or with a URL the program printed | immediate | the run's identities |
| Bucket stats | Admin Ops `GET /admin/bucket?stats` (`rgw.main`, `rgw.multimeta`, `num_shards`) | immediate | bucket name |
| Requests the program made | the request tap: operation, status, bytes in and out, start and end time, concurrency | immediate | the access key in the signature (`Credential=` or `X-Amz-Credential`) |
| Webhook deliveries | the engine's sink route `/s3sink/<run-id>` | about 1 s | run id in the URL |
| Program output | runner stdout/stderr, exit code | immediate | the run |
| Scenario metrics | the tap's `/_tap/metrics` (per service) and the bucket exporter, scraped by VictoriaMetrics | 15 s | the service's access key |

## Check types

| Type | Parameters | Passes when | Failure message example |
|---|---|---|---|
| objects | `bucket`, `prefix`, `where: {key, key_regex, content_type, metadata, storage_class, size, body, body_json}`, `count`, `keys`, `absent` | the bucket's current objects match | "reports/ holds 3 objects, expected 0. Still there: reports/a.csv, reports/b.csv, ..." |
| versions | `bucket`, `prefix`, `key`, `versions`, `current`, `noncurrent`, `delete_markers`, `original_ids` | version and delete-marker counts match; with `original_ids`, current versions are the seeded ones | "docs/a.txt has a new version (3f9a...); the original was restored by uploading again, not by removing the delete marker" |
| bucket | `bucket`, `versioning`, `object_lock`, `lifecycle_rules`, `cors`, `policy` | the bucket's configuration reads back as expected (secondary to a behavioural check) | "versioning is Suspended, expected Enabled" |
| uploads | `bucket`, `count` | open multipart uploads (ListMultipartUploads and `rgw.multimeta`) are within range | "2 uploads were never completed or aborted: big.bin (started 14 s into the run), ..." |
| stats | `bucket`, `field`, `value` | an Admin Ops bucket-stats field is in range | "rgw.multimeta holds 3 objects" |
| access | `attempts: [{as, op, bucket, key, prefix, sse, expect}]` | every attempt is allowed or denied as expected | "the peer could read payroll/jan.csv (expected AccessDenied)" |
| presigned | `pattern` (a regex for the URL in output), `attempts: [{method, key, content_type, after_s, expect}]` | the printed URL works and fails exactly as expected | "the URL still worked 25 s later; it should expire after 20 s" |
| post_policy | `pattern` (JSON on one output line), `attempts: [{key, size, content_type, expect}]` | the checker's POSTs succeed and fail as expected | "a 5,000-byte upload was accepted; the policy should cap the size" |
| cors | `bucket`, `key`, `origin`, `method`, `expect` | the preflight is allowed or refused | "the preflight from https://evil.example.net was allowed" |
| requests | `op`, `status`, `count`, `concurrency`, `bytes_out`, `retries`, `who` | the tap's records of the run's requests match | "your program made 7 ListObjectsV2 requests for 50 lookups; at most 1 expected" |
| webhook | `keys`, `count` | the sink received exactly these object keys | "received images/b.png, which the filter should exclude" |
| output | `contains`, `regex`, `json` | stdout matches | "no line matches total_bytes=<number>" |
| exit | none | the program exited 0 | "the program exited 1: MemoryError" |
| probe | `features` | the program's JSON report matches what the checker observes the store do | "you report if_match_put=true; the store answered 412 to a matching If-Match" |

## Scenario

- **Components:** `docshare`, one process (`scenarios/docshare/app.py`) running five services
  with an RGW user each, all through the request tap: `uploads` (stores documents, 1 in 60 of
  them 6 MiB and uploaded in 5 MiB parts, rewrites each tenant's index in the `state` bucket), `thumbnailer` (reads new
  documents, writes previews; a 403 or 503 is retried later while the document is still tracked), `reports` (lists each tenant's prefix every 30 s and totals it),
  `links` (presigns and fetches downloads of random older documents; it has `s3:ListBucket`, so
  a missing document answers 404, not 403) and `retention` (owns the buckets, applies the
  platform's lifecycle and bucket settings, deletes documents older than 20 minutes). Buckets:
  `docshare-docs`, `docshare-state`. At start (and on reset) retention seeds an archive of 600
  documents per tenant under `docs/<tenant>/2025/`, so listings and lifecycle have something
  to act on. The auditor user can read both buckets' contents and configuration (bucket policy).
  Tenants: fernwood, halcyon, tidewater, marlow, quarrystone, brightwell.
- **Background traffic:** `uploads` writes about 2 documents a second across 6 tenants;
  `links` downloads 3 a second; `reports` runs every 30 s; `thumbnailer` follows uploads.
- **Reset:** `POST /svc/<service>/_chaos {"reset": true}` for every service. The retention
  service re-applies the healthy lifecycle (`expire-scratch` on `tmp/` only), the healthy bucket
  policy, versioning off on `docshare-state` (and deletes its noncurrent versions), aborts open
  uploads, tops up the archive and stops tracking documents a fault deleted (otherwise `links`
  keeps fetching them, 404, and the thumbnailer keeps retrying them, 403, for up to 20 minutes);
  uploads re-enables retries and the baseline 3% slowdown;
  reports restores its prefix.
  Each step reads back the configuration and reports `ok: false` with the step that failed.

## Fault catalogue

| Fault | Parameters | Injected by | Removed by | Time limit | Evidence |
|---|---|---|---|---|---|
| `lifecycle-everything` | `days` (default 2 lab days) | `retention` chaos `{"lifecycle_everything": true}`: the expire rule loses its prefix | reset: healthy rule re-applied | the fault TTL (lessons), the incident's end (drills) | `metric:s3tap_requests_total` 404s for `links`; `metric:s3_bucket_objects` falls; GetBucketLifecycleConfiguration |
| `orphan-parts` | none | `uploads` chaos `{"orphan_parts": true}`: large uploads fail at complete and are not aborted | reset: open uploads aborted | as above | `metric:s3_bucket_incomplete_uploads` rises; ListMultipartUploads |
| `policy-deny` | none | `retention` chaos `{"policy_deny": true}`: a Deny on `docs/*` for the thumbnailer | reset: healthy policy | as above | `metric:s3tap_requests_total` 403s for `thumbnailer`; GetBucketPolicy |
| `list-everything` | none | `reports` chaos `{"list_everything": true}`: listings lose the tenant prefix | reset | as above | `metric:s3tap_requests_total` ListObjectsV2 rate for `reports`; `metric:s3tap_request_seconds` |
| `versioned-rewrites` | none | `retention` chaos `{"versioned_rewrites": true}`: versioning on `docshare-state` | reset: versioning suspended, noncurrent versions deleted | as above | `metric:s3_bucket_versions` rises while `metric:s3_bucket_objects` is flat |
| `slowdown` | `rate` (share of requests, default 0.12) | tap fault for the `uploads` service's key | reset | as above | `metric:s3tap_requests_total` with `code="503"` |
| `no-retries` | none | `uploads` chaos `{"retries": 0}` | reset: retries 5, standard mode | as above | 503s not followed by a repeat of the same request; app errors in `/_stats` |

Lesson faults (not the shared scenario): the tap's per-run `slowdown` and `slowdown_over`
(503 above a concurrency) apply to one run's keys only and end with the run.

## Isolation

- **Per run:** RGW users `run-<id>` (owner) and `run-<id>-peer`, an IAM account `run-<id>` when
  the lesson asks for one, buckets `run-<id>-<name>`, tap records keyed by the run's access keys,
  a webhook sink keyed by the run id. Users are purged with their data (`DELETE /admin/user?purge-data`)
  10 minutes after the run; a reaper removes any `run-*` user older than an hour.
- **Shared on purpose:** the docshare scenario, with faults that expire after the course's
  fault TTL; drills take the scenario lock.
- **Controller operations:** none. Every infrastructure action is an HTTP call to RGW's
  Admin Ops API or to the tap, identical with Docker Compose and on OpenShift.

## Spike

Command:

```text
cd courses/s3/docs/evidence && python3 engine_spike.py
```

Output:

```text
create user: 200
create peer: 200
create account: 200 RGW77722657483405497
after 15s: {'archive/a.bin': 'COLD', 'archive/b.bin': 'COLD', 'keep.txt': 'STANDARD', 'logs/small.txt': 'STANDARD'}
COLD object readable: True COLD
peer PUT without SSE: allowed
peer PUT with SSE-KMS: allowed
Null-condition variant, PUT without SSE: denied AccessDenied
preflight https://app.example.com 200 https://app.example.com
preflight https://evil.example.net 403 None
POST ok: 204
POST too big: 400
POST outside prefix: 403
POST wrong type: 403
delete user (purge): 200
```

The spike shows: a run's owner and peer users and an IAM account created through the Admin
Ops API; a lifecycle transition to `COLD` and a size-filtered expiry within two lab days;
a Deny with `StringNotEquals` on an absent condition key letting unencrypted uploads through
while the `Null` variant blocks them (the lesson `s3-access/conditions` is built on this);
CORS preflights and presigned POST limits enforced; users purged with their data.
