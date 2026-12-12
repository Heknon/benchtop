# Platform: S3 on Ceph RGW 19.2 (vendor-neutral lessons)

## Decision

The course runs on Benchtop's shared platform: the catalog, the React UI, the runner,
accounts and progress, quizzes, query lessons and the drills engine that runs incidents.
The other engines grade telemetry, a broker or a cluster. This one grades what an **S3
store** did, so the new parts are an engine (`server/benchtop/engines/s3/`) and a store:

- **A real S3 store.** One Ceph cluster in a container (`deploy/store/ceph-lab.sh`): a
  monitor, one OSD on memstore and the object gateway (RGW) on 7480. It implements the
  S3 API that the lessons teach, including lifecycle, versioning, Object Lock, bucket
  policies, IAM accounts, presigned URLs, POST policies, CORS, SSE-KMS and bucket
  notifications. One lifecycle "day" is 10 seconds (`rgw_lc_debug_interval`), so
  lifecycle lessons finish in seconds. Lessons stay vendor-neutral: they teach the S3
  API through boto3 and say when RGW differs from AWS or StorageGRID.
- **Per-run isolation.** Each run gets an RGW user `run-<id>` (or an IAM account and its
  root when the lesson says `account: true`), optional peer users, and buckets named
  `run-<id>-<name>`, seeded from the lesson's `s3:` block (`runs.py`). Runs are purged
  `BENCHTOP_S3_KEEP_S` seconds after they end.
- **The request tap.** Learner code and docshare talk to the store through a small
  proxy in the API process (`tap.py`, port 7481). It records every request with its
  operation, status, bytes, duration and concurrency, attributes it to a run or a
  scenario service by access key, can inject 503 SlowDown for a run or a service (RGW's
  own rate limits are not enforced on this build), and exports Prometheus metrics.
- **Checks observe, they don't trust.** Checks read the store as the admin or the
  owner, try access as other identities, read the tap's records, fetch presigned URLs
  after they expire, and receive the run's bucket notifications on `/s3sink/<run>`
  (`checks.py`). A program's own claims are only graded by `probe` checks, which
  re-measure what the program reports.

## Start

```bash
./benchtop up                 # includes s3store, docshare, VictoriaMetrics and Grafana
open http://localhost:8000    # the course
```

Grafana (`http://localhost:3000`) has the *docshare on S3* dashboard under
**S3 & Object Storage**. To work on lessons without Docker, start the store with
`CEPH_DIR=/tmp/ceph-lab bash courses/s3/deploy/store/ceph-lab.sh` (needs the Ceph
packages) and the API with `BENCHTOP_COURSES=s3 BENCHTOP_RELOAD=true
BENCHTOP_S3_RGW_URL=http://127.0.0.1:7480 python3 -m benchtop api`.

## Content

| Folder | Holds |
|---|---|
| `lessons/s3-basics/` | the model: endpoints and buckets, keys, metadata, ETags and conditions, listing, errors, deleting |
| `lessons/s3-data/` | moving data: multipart, the transfer manager, ranged and parallel reads, streaming, checksums, copies, retries |
| `lessons/s3-versions/` | versioning, delete markers, lifecycle rules, storage classes, noncurrent cost, Object Lock |
| `lessons/s3-access/` | bucket and identity policies, Deny, conditions, public access, presigned URLs and POST, encryption |
| `lessons/s3-design/` | design at scale: key and prefix layout, listing at scale, notifications, concurrency, find-without-listing |
| `lessons/s3-incidents/` | six capstone incidents on docshare |
| `scenarios/docshare/` | a document platform on S3: uploads, thumbnailer, reports, links, retention |
| `backends/victoriametrics/` | the metrics backend, its adapter and the docshare dashboard |

## Lesson kinds

| Kind | Workbench | Graded by |
|---|---|---|
| code | editor + output + the run's requests (from the tap) + its buckets | checks against the store, the requests, access attempts and webhooks |
| quiz | multiple choice and free text | answers |
| incident | docshare with a fault at a random time; Grafana, Explore and a read-only `s3api` console | time, diagnosis and an evidence query against VictoriaMetrics |

## Check types

| Type | Reads | Defined in |
|---|---|---|
| objects, versions, uploads, stats | the run's buckets after the run (lifecycle lessons poll until `wait_days` have passed) | `server/benchtop/engines/s3/checks.py` |
| bucket | versioning, lifecycle, CORS, policy, Object Lock configuration | `checks.py` |
| access | what another identity (peer, IAM user, anonymous) may do now | `checks.py` |
| presigned, post_policy, cors | URLs and forms the program printed, used before and after expiry | `checks.py` |
| requests | the tap's records: operations, status, concurrency, ranges, retries, bytes | `checks.py`, `tap.py` |
| webhook | bucket notifications the gateway pushed for the run | `checks.py` |
| output, exit, probe | the program's output, exit code and its feature report re-measured | `checks.py` |

The reference for authors is [`adapter.md`](adapter.md).

## Runner isolation

| Control | Setting |
|---|---|
| User | the runner's unprivileged user, all capabilities dropped |
| Credentials | the run's own keys only (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`), plus peer keys a lesson asks for |
| Network | the API's port 7481 (the tap) and 8000. Never the store directly: the runner's NetworkPolicy has no rule for it |
| Limits | the runner's CPU and memory limits; lessons may set `runtime.timeout` and `memory_mb` |

A run's user owns only its own buckets. The tap forwards every request (requests with keys it doesn't know are recorded as `unknown`), and the store authenticates them.
The incidents' console runs as docshare's auditor, who can read the scenario's buckets
and configuration and change nothing.

## Multi-user and deployment

| Requirement | How the S3 course meets it |
|---|---|
| Per-user isolation | each run gets its own RGW user (or IAM account) and buckets `run-<id>-<name>`; the keys handed to learner code own only those buckets |
| Shared scenario | one docshare per deployment; lesson and incident faults go through the platform's scenario API, expire after `BENCHTOP_FAULT_TTL`, and reset re-applies the healthy configuration with read-back |
| Arbitrary UID | docshare runs from the Benchtop image like the other scenarios; `s3store` runs the upstream Ceph image as root with every capability dropped (see `docs/openshift.md` for the SCC note) |
| Routes | learners open Grafana and Explore through the existing Grafana route (`BENCHTOP_S3_GRAFANA_URL`); the store and the tap are in-cluster only |
| NetworkPolicies | the runner may reach the API's port 8000 and the tap on 7481, never the store; the store is reached by the API and docshare |
| Auth | the platform's (LDAP or local accounts); scenario control can be limited to admins |
| Secrets | the gateway's admin keys and docshare's service secret are generated once into the `<release>-s3` Secret; nothing is baked into the image |
| Controller RBAC | not needed: no node-level faults. Faults are docshare settings and tap-injected 503s, applied by the API |

Deployed by `compose.yaml` (`s3store`, `docshare`) and the Helm chart (`templates/s3.yaml`,
`courses.s3.*` values).

## Smoke lesson

`s3-basics/first-object`: the starter stores nothing, so it fails "the object is
stored". The solution passes all checks.
