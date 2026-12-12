# Concept map: S3 and object storage, for the people who build on it

## Subject

- **Target:** the S3 API as applications use it, through boto3 1.44 (`target/VERSION`), run
  against Ceph RGW 19.2.3 squid (`target/ceph/VERSION`) on a single-node cluster
  (`deploy/store/ceph-lab.sh`). Taught vendor-neutrally: the course's audience runs Ceph RGW
  and NetApp StorageGRID, and many also use AWS S3. Where stores differ, lessons say so and
  show how to find out on your own store.
- **Audience:** application developers, data engineers and architects who store and read
  data in S3: not the people who operate the storage cluster. They know Python and HTTP,
  have used a file system and a database, and may have uploaded a file to a bucket once.
- **Evidence used:** scripts run against the lab store at the pinned version, with their
  output (`docs/evidence/*.py`, `*.out`); botocore's S3, IAM, SNS and STS API models
  (`target/botocore/data/*/service-2.json`); boto3's transfer manager and botocore's retry
  handlers; RGW's option list (`target/ceph/rgw-options.txt`). There is no issue tracker or
  history for the target; confusion scores of 4 and 5 cite an evidence script whose output
  shows the behaviour people get wrong, or an API-model doc string that warns about it.

## Inventory

| Component | Kind | Artifacts |
|---|---|---|
| S3 API: objects | HTTP API | `target/botocore/data/s3/service-2.json#PutObject`, `target/botocore/data/s3/service-2.json#GetObject`, `target/botocore/data/s3/service-2.json#HeadObject` |
| S3 API: listing | HTTP API | `target/botocore/data/s3/service-2.json#ListObjectsV2`, `target/botocore/data/s3/service-2.json#ListObjectVersions` |
| S3 API: multipart | HTTP API | `target/botocore/data/s3/service-2.json#CreateMultipartUpload`, `target/botocore/data/s3/service-2.json#ListMultipartUploads` |
| S3 API: bucket configuration | HTTP API | `target/botocore/data/s3/service-2.json#PutBucketLifecycleConfiguration`, `target/botocore/data/s3/service-2.json#PutBucketPolicy`, `target/botocore/data/s3/service-2.json#PutBucketVersioning` |
| IAM API (RGW accounts) | HTTP API | `target/botocore/data/iam/service-2.json#PutUserPolicy`, `docs/evidence/iam_accounts.py` |
| SNS API (bucket notifications) | HTTP API | `target/botocore/data/sns/service-2.json#CreateTopic`, `docs/evidence/notifications.py` |
| boto3 transfer manager | library | `target/boto3/s3/transfer.py#TransferConfig` |
| botocore retries | library | `target/botocore/retries/standard.py#RetryPolicy`, `target/botocore/retries/adaptive.py`, `target/botocore/config.py#Config` |
| botocore signing | library | `target/botocore/signers.py#generate_presigned_url`, `target/botocore/signers.py#generate_presigned_post` |
| Ceph RGW | gateway | `target/ceph/rgw-options.txt#rgw_lc_debug_interval`, `target/ceph/rgw-options.txt#rgw_max_objs_per_shard`, `deploy/store/ceph-lab.sh` |
| RGW Admin Ops API | HTTP API | `docs/evidence/rgwadmin.py#admin`, `api:/admin/bucket?stats` |

## Concepts

Scores are 1–5. Priority = frequency + blast + confusion.

| id | Concept | Freq | Blast | Confusion | Priority | Artifacts | Confusion evidence |
|---|---|---|---|---|---|---|---|
| object-model | Buckets hold objects; an object is a key, bytes and metadata, written whole; the namespace is flat | 5 | 3 | 4 | 12 | `target/botocore/data/s3/service-2.json#PutObject` | `docs/evidence/listing.out`: a HEAD on a "folder" with no marker object answers 404 |
| bucket-naming | Bucket names: 3–63 characters, DNS-compatible, unique per store or region | 3 | 2 | 3 | 8 | `target/botocore/data/s3/service-2.json#CreateBucket` | `docs/evidence/features.out`: two-character names answer InvalidBucketName |
| endpoints-addressing | Endpoint URL, region, path-style versus virtual-hosted-style addressing | 4 | 2 | 4 | 10 | `target/botocore/config.py#Config`, `target/ceph/rgw-options.txt#rgw_dns_name` | path-style is required on stores without wildcard DNS (`rgw_dns_name` unset) |
| credentials | Access keys, where SDKs look for them, and keeping them out of code | 5 | 4 | 3 | 12 | `target/botocore/config.py#Config`, `cmd:aws configure` | none local; scored 3 |
| object-crud | PUT, GET, HEAD, DELETE on single objects | 5 | 2 | 2 | 9 | `target/botocore/data/s3/service-2.json#DeleteObject` | none local; scored 2 |
| metadata | Content-Type and user metadata (`x-amz-meta-*`); metadata is immutable; change it by copying in place | 4 | 2 | 4 | 10 | `target/botocore/data/s3/service-2.json#CopyObject` | `docs/evidence/semantics.out`: copy-in-place without `MetadataDirective=REPLACE` answers InvalidRequest |
| prefixes-delimiters | Folders are an illusion: prefixes, delimiters, CommonPrefixes and zero-byte "folder" markers | 5 | 3 | 5 | 13 | `target/botocore/data/s3/service-2.json#ListObjectsV2` | `docs/evidence/listing.out`: an empty "folder" lists itself; `KeyCount` counts common prefixes |
| list-pagination | A listing returns at most 1000 entries; continuation tokens; paginators | 5 | 4 | 4 | 13 | `target/botocore/data/s3/service-2.json#ListObjectsV2` | `docs/evidence/listing.out`: `MaxKeys=5000` still returns 1000 |
| etags | ETag is the MD5 of the bytes only for single-part, unencrypted uploads | 3 | 3 | 4 | 10 | `target/botocore/data/s3/service-2.json#ETag` | `docs/evidence/features.out`: multipart ETag `...-2` |
| conditional-requests | If-None-Match and If-Match: 304, 412, create-only writes | 3 | 3 | 4 | 10 | `target/botocore/data/s3/service-2.json#IfNoneMatch` | `docs/evidence/semantics.out`: RGW 19.2 answers 412 to If-Match on PUT even when the ETag matches |
| error-codes | 403 versus 404, NoSuchKey versus NoSuchBucket, and why a missing key can answer 403 | 4 | 3 | 4 | 11 | `target/botocore/data/s3/service-2.json#NoSuchKey` | `docs/evidence/semantics.out`: without `s3:ListBucket`, a missing key answers 403 |
| delete-semantics | DELETE is idempotent; DeleteObjects takes up to 1000 keys | 3 | 3 | 3 | 9 | `target/botocore/data/s3/service-2.json#DeleteObjects` | `docs/evidence/semantics.out`: DELETE of a key that never existed answers 204 |
| multipart-upload | Multipart: create, upload parts (5 MiB minimum except the last, 10,000 maximum), complete | 4 | 3 | 3 | 10 | `target/botocore/data/s3/service-2.json#UploadPart`, `target/botocore/data/s3/service-2.json#CompleteMultipartUpload` | `docs/evidence/features.out`: EntityTooSmall at complete, not at upload |
| transfer-manager | boto3's `upload_file`/`download_file` and `TransferConfig`: thresholds, chunk size, concurrency | 4 | 2 | 3 | 9 | `target/boto3/s3/transfer.py#TransferConfig` | none local; scored 3 |
| incomplete-multipart | Uploads never completed or aborted keep their parts, invisible to listings and still stored | 3 | 4 | 5 | 12 | `target/botocore/data/s3/service-2.json#ListMultipartUploads`, `api:/admin/bucket?stats` | `docs/evidence/lifecycle_timing.out`: an open upload shows as `rgw.multimeta` in bucket stats, not in ListObjectsV2 |
| ranged-gets | Range requests: partial reads, parallel downloads, resuming | 3 | 2 | 2 | 7 | `target/botocore/data/s3/service-2.json#Range` | none local; scored 2 |
| checksums | Content-MD5 and `x-amz-checksum-*`: the store refuses bytes that do not match | 3 | 4 | 3 | 10 | `target/botocore/data/s3/service-2.json#ChecksumAlgorithm` | `docs/evidence/features.out`: BadDigest on a wrong Content-MD5 |
| server-side-copy | CopyObject: copy without downloading; 5 GB limit, UploadPartCopy beyond it | 3 | 2 | 3 | 8 | `target/botocore/data/s3/service-2.json#UploadPartCopy` | none local; scored 3 |
| retries-backoff | 503 SlowDown and 5xx: retry with exponential backoff and jitter; botocore retry modes | 4 | 4 | 4 | 12 | `target/botocore/retries/standard.py#RetryPolicy`, `target/botocore/data/_retry.json` | `docs/evidence/throttling.out`: a gateway can be configured to throttle and still not do it; clients must handle 503 whoever sends it |
| streaming | Read bodies in chunks; do not load large objects into memory | 3 | 3 | 2 | 8 | `target/botocore/data/s3/service-2.json#GetObjectOutput` | none local; scored 2 |
| versioning | Versioning states (unversioned, enabled, suspended) and version ids | 3 | 4 | 3 | 10 | `target/botocore/data/s3/service-2.json#PutBucketVersioning` | none local; scored 3 |
| delete-markers | In a versioned bucket DELETE adds a delete marker; the data stays; removing the marker restores it | 3 | 4 | 4 | 11 | `target/botocore/data/s3/service-2.json#DeleteMarker` | `docs/evidence/features.out`: after DELETE, GET answers NoSuchKey while three versions remain |
| noncurrent-cost | Every overwrite in a versioned bucket keeps the old version, stored and billed | 3 | 4 | 4 | 11 | `target/botocore/data/s3/service-2.json#ListObjectVersions` | `docs/evidence/lifecycle_timing.out`: noncurrent versions accumulate until a rule removes them |
| lifecycle-rules | Lifecycle (ILM) rules: filters by prefix, tag and size; Expiration; rule ids | 3 | 5 | 4 | 12 | `target/botocore/data/s3/service-2.json#LifecycleRule`, `target/ceph/rgw-options.txt#rgw_lc_debug_interval` | `docs/evidence/lifecycle_timing.out`: an empty-prefix filter applies to the whole bucket |
| lifecycle-versioned | In a versioned bucket Expiration only adds delete markers; NoncurrentVersionExpiration and ExpiredObjectDeleteMarker free the space | 2 | 4 | 5 | 11 | `target/botocore/data/s3/service-2.json#NoncurrentVersionExpiration` | `docs/evidence/lifecycle_timing.out`: `tmp/` objects got delete markers and their data stayed as noncurrent versions |
| abort-mpu-rule | AbortIncompleteMultipartUpload rules clean up abandoned uploads | 2 | 3 | 3 | 8 | `target/botocore/data/s3/service-2.json#AbortIncompleteMultipartUpload` | `docs/evidence/lifecycle_timing.out` |
| storage-classes | Storage classes and transition rules; each store names and implements its tiers differently | 2 | 3 | 3 | 8 | `target/botocore/data/s3/service-2.json#Transition`, `deploy/store/ceph-lab.sh` | `docs/evidence/features.out`: an undefined class answers InvalidArgument |
| object-lock | Object Lock (WORM): retention in governance or compliance mode, legal hold; needs versioning | 2 | 5 | 3 | 10 | `target/botocore/data/s3/service-2.json#PutObjectLockConfiguration` | `docs/evidence/features.out`: deleting a locked version answers "forbidden by object lock" |
| replication | Replication between buckets or sites: needs versioning; copies deletes and mistakes too | 2 | 4 | 3 | 9 | `target/botocore/data/s3/service-2.json#PutBucketReplication` | none local; scored 3 |
| policy-evaluation | Who can do what: identities, identity policies, bucket policies; explicit Deny beats Allow beats the implicit deny | 4 | 5 | 4 | 13 | `target/botocore/data/iam/service-2.json#PutUserPolicy`, `target/botocore/data/s3/service-2.json#PutBucketPolicy` | `docs/evidence/iam_accounts.out` |
| bucket-policy | Bucket policies: Principal, Action, Resource (`bucket` versus `bucket/*`), Condition | 4 | 5 | 4 | 13 | `target/botocore/data/s3/service-2.json#PutBucketPolicy` | `docs/evidence/semantics.out`: ListBucket on `bucket/*` grants nothing |
| policy-conditions | Conditions: `s3:prefix`, `aws:SourceIp`, `aws:SecureTransport`, tags; missing keys; stores differ | 3 | 4 | 4 | 11 | `target/botocore/data/s3/service-2.json#PutBucketPolicy` | `docs/evidence/policy_conditions.out`: a Deny on `aws:SecureTransport` lets plain HTTP through on RGW 19.2 |
| prefix-access | Least privilege per prefix: tenants and teams that share a bucket | 3 | 4 | 3 | 10 | `docs/evidence/iam_accounts.py` | none local; scored 3 |
| acls-legacy | ACLs and canned ACLs: what they grant, why policies replaced them | 2 | 4 | 3 | 9 | `target/botocore/data/s3/service-2.json#PutObjectAcl` | none local; scored 3 |
| public-access | Anonymous access through `Principal: *`; Public Access Block | 2 | 5 | 3 | 10 | `target/botocore/data/s3/service-2.json#PutPublicAccessBlock` | `docs/evidence/policy_conditions.out`: on RGW 19.2, BlockPublicAcls also refuses plain PUTs |
| presigned-urls | Presigned URLs: a signed request anyone holding it can make, until it expires | 4 | 4 | 4 | 12 | `target/botocore/signers.py#generate_presigned_url` | `docs/evidence/semantics.out`: generating a URL never calls the store; RGW accepts 8-day URLs that AWS refuses |
| presigned-post | Presigned POST: browser uploads with a policy (key prefix, size range, content type) | 2 | 3 | 4 | 9 | `target/botocore/signers.py#generate_presigned_post` | `docs/evidence/semantics.out`: a presigned PUT binds Content-Type, a mismatch answers 403 |
| cors | CORS rules so browsers may call the store directly | 2 | 2 | 4 | 8 | `target/botocore/data/s3/service-2.json#PutBucketCors` | none local; scored 4 from the presigned-post evidence (browser uploads fail without it) |
| encryption | SSE-S3, SSE-KMS, SSE-C, client-side encryption; who holds the key | 3 | 4 | 3 | 10 | `target/botocore/data/s3/service-2.json#SSECustomerKey`, `target/ceph/rgw-options.txt#rgw_crypt_require_ssl` | `docs/evidence/semantics.out`: an SSE-C object is unreadable without its key |
| temporary-credentials | Short-lived credentials (STS AssumeRole) instead of long-lived keys | 2 | 4 | 3 | 9 | `target/botocore/data/sts/service-2.json#AssumeRole` | none local; scored 3 |
| key-design | Key naming: what a prefix is to the store, sequential and date prefixes, spreading load | 3 | 3 | 5 | 11 | `target/ceph/rgw-options.txt#rgw_override_bucket_index_max_shards` | `docs/evidence/features.out`: RGW indexes keys by hash across shards (11 by default, `api:/admin/bucket?stats`), AWS partitions by prefix: the same advice does not apply everywhere |
| tenancy-layout | Bucket per tenant versus prefix per tenant: limits, policies, lifecycle, cost reporting | 3 | 4 | 3 | 10 | `target/ceph/rgw-options.txt#rgw_user_max_buckets` | none local; scored 3 |
| bucket-index | Large buckets on RGW: index shards, objects per shard, resharding; listing slows as a bucket grows | 2 | 4 | 4 | 10 | `target/ceph/rgw-options.txt#rgw_max_objs_per_shard`, `target/ceph/rgw-options.txt#rgw_dynamic_resharding` | `docs/evidence/features.out`: a new bucket has 11 index shards |
| listing-at-scale | Do not list to find things: keep an index or manifest; listing is slow, paged and costs requests | 3 | 4 | 4 | 11 | `target/botocore/data/s3/service-2.json#ListObjectsV2` | `docs/evidence/listing.out`: a full listing takes one request per 1000 keys |
| small-objects | Many small objects: per-request cost and latency dominate; batch or pack them | 3 | 3 | 3 | 9 | `target/botocore/data/s3/service-2.json#PutObject` | none local; scored 3 |
| parallelism | Concurrency: threads, `max_pool_connections`, and what parallel requests buy | 3 | 3 | 3 | 9 | `target/botocore/config.py#Config` | `docs/evidence/listing.out`: 3000 PUTs with 32 threads in 8 s |
| consistency | Strong read-after-write, last writer wins, no locks, no append, no rename | 3 | 4 | 4 | 11 | `target/botocore/data/s3/service-2.json#PutObject` | `docs/evidence/semantics.out`: eight concurrent PUTs all succeed and one body survives |
| no-rename | Renaming a "folder" is a copy and a delete per object | 3 | 2 | 4 | 9 | `target/botocore/data/s3/service-2.json#CopyObject` | none local; scored 4 from the folder evidence in `docs/evidence/listing.out` |
| notifications | Bucket notifications: react to new objects instead of polling listings | 2 | 3 | 3 | 8 | `target/botocore/data/s3/service-2.json#PutBucketNotificationConfiguration`, `docs/evidence/notifications.py` | `docs/evidence/notifications.out`: prefix and suffix filters apply |
| cost-model | What a bill is made of: storage (including versions and parts), requests, egress | 3 | 4 | 3 | 10 | `api:/admin/usage`, `api:/admin/bucket?stats` | none local; scored 3 |
| quotas | Bucket and user quotas: the store refuses writes past them | 2 | 2 | 3 | 7 | `api:/admin/bucket?quota` | none local; scored 3 |
| compatibility | "S3-compatible" is not identical: find out what your store supports and how it answers | 3 | 3 | 4 | 10 | `docs/evidence/features.py`, `docs/evidence/policy_conditions.py` | `docs/evidence/features.out`, `docs/evidence/semantics.out`: SSE-S3, bucket logging, If-Match on PUT differ |
| s3-select | S3 Select: SQL over one object | 1 | 1 | 2 | 4 | `target/botocore/data/s3/service-2.json#SelectObjectContent` | none local |
| website-hosting | Static website hosting from a bucket | 1 | 2 | 2 | 5 | `target/botocore/data/s3/service-2.json#PutBucketWebsite` | none local |
| requester-pays | Requester-pays buckets | 1 | 1 | 2 | 4 | `target/botocore/data/s3/service-2.json#RequestPayer` | none local |
| archive-restore | Archive tiers that need a restore before reading (Glacier-style) | 1 | 3 | 3 | 7 | `target/botocore/data/s3/service-2.json#RestoreObject` | none local |
| access-logging | Server access logs written to a bucket | 2 | 2 | 2 | 6 | `target/botocore/data/s3/service-2.json#PutBucketLogging` | `docs/evidence/notifications.out`: RGW 19.2 answers MethodNotAllowed |
| cluster-operations | Running the store: placement, pools, erasure coding, multisite, gateway sizing | 1 | 3 | 2 | 6 | `deploy/store/ceph-lab.sh` | none local |

## Failure modes

| Concept | What breaks | Symptom | Signal that shows it |
|---|---|---|---|
| object-model | Code treats keys as paths: checks a "folder" exists, expects a rename to be atomic | 404 on the folder; partially renamed trees | HEAD on the prefix answers 404 (`docs/evidence/listing.out`, confirmed) |
| credentials | Keys hard-coded, committed or shared across services; one leak exposes every bucket | requests signed by a key nobody owns; InvalidAccessKeyId after rotation | `InvalidAccessKeyId` (`docs/evidence/iam_accounts.py` first run, confirmed); usage per user (`api:/admin/usage`) |
| prefixes-delimiters | Listing with a prefix that lacks the trailing slash, or counting `KeyCount` as objects | `reports/2026` also matches `reports/2026-old/`; counts too high | ListObjectsV2 output (`docs/evidence/listing.out`, confirmed) |
| list-pagination | Code reads one listing page | exactly 1000 objects processed, the rest silently skipped | `IsTruncated: true` (`docs/evidence/listing.out`, confirmed) |
| etags | ETag compared with a local MD5 after a multipart upload | integrity check fails on every large file | ETag with `-N` suffix (`docs/evidence/features.out`, confirmed) |
| conditional-requests | Two writers overwrite each other; If-Match on PUT assumed portable | lost updates; 412 on a store without If-Match | `PreconditionFailed` (`docs/evidence/semantics.out`, confirmed) |
| error-codes | A 403 treated as "missing" or a 404 as "forbidden"; retries on 4xx | wrong fallbacks; retry storms | status and error code (`docs/evidence/semantics.out`, confirmed) |
| delete-semantics | Code expects DELETE of a missing key to fail, or deletes keys one by one | silent no-ops; tens of thousands of requests | 204 on a missing key; DeleteObjects result (`docs/evidence/semantics.out`, confirmed) |
| multipart-upload | Parts smaller than 5 MiB, or more than 10,000 parts | CompleteMultipartUpload fails after every part uploaded | `EntityTooSmall` at complete (`docs/evidence/features.out`, confirmed) |
| incomplete-multipart | Failed uploads never aborted | bucket usage grows while the object count is flat | `rgw.multimeta` in bucket stats; ListMultipartUploads (`docs/evidence/lifecycle_timing.out`, confirmed) |
| checksums | Bytes corrupted between client and store go unnoticed | wrong data served later | `BadDigest` when a checksum is sent (`docs/evidence/features.out`, confirmed) |
| retries-backoff | No retries, or retries without backoff | 503 errors surface to users; retry storms keep the gateway overloaded | 503 SlowDown status counts per client (the lab's request tap, confirmed in phase 4) |
| streaming | `Body.read()` on a multi-GB object | memory errors in the worker | process RSS; MemoryError (not confirmed: needs objects larger than the lab's runner memory limit) |
| versioning | Versioning enabled without a noncurrent rule; suspended expecting history to vanish | storage grows forever | ListObjectVersions counts (`docs/evidence/lifecycle_timing.out`, confirmed) |
| delete-markers | "Deleted" data still stored; restores done by re-uploading | storage does not drop; restore confusion | DeleteMarkers in ListObjectVersions (`docs/evidence/features.out`, confirmed) |
| noncurrent-cost | A frequently rewritten object in a versioned bucket | thousands of versions of one key | ListObjectVersions (`docs/evidence/lifecycle_timing.out`, confirmed) |
| lifecycle-rules | A rule with an empty or wrong prefix expires data that should stay | objects disappear on a schedule | GetBucketLifecycleConfiguration; objects vanish one "day" after upload (`docs/evidence/lifecycle_timing.out`, confirmed) |
| lifecycle-versioned | Expiration on a versioned bucket expected to free space | usage unchanged after expiry | noncurrent versions remain (`docs/evidence/lifecycle_timing.out`, confirmed) |
| abort-mpu-rule | No abort rule | parts from crashed uploads accumulate | ListMultipartUploads (`docs/evidence/lifecycle_timing.out`, confirmed) |
| storage-classes | Writing a class the store does not define | InvalidArgument on PUT | error code (`docs/evidence/features.out`, confirmed) |
| object-lock | Compliance retention set by mistake | data cannot be deleted by anyone until it expires | "forbidden by object lock" (`docs/evidence/features.out`, confirmed) |
| replication | Treated as a backup | a bad delete or overwrite replicates | not confirmed on the lab (single site): taught as judgment |
| policy-evaluation | An Allow added, but an explicit Deny elsewhere wins; or no Allow at all | AccessDenied that "should" work | AccessDenied (`docs/evidence/iam_accounts.out`, confirmed) |
| bucket-policy | `s3:ListBucket` granted on `bucket/*`, `s3:GetObject` on `bucket` | listing or reading is denied | AccessDenied (`docs/evidence/semantics.out`, confirmed) |
| policy-conditions | A Deny conditioned on a key the store never sets | the Deny never applies | requests the Deny was meant to block succeed (`docs/evidence/policy_conditions.out`, confirmed) |
| prefix-access | A tenant's credentials can read other tenants' prefixes | data leak across tenants | GET of another prefix succeeds (`docs/evidence/iam_accounts.out`, confirmed) |
| acls-legacy | `public-read` ACL on objects | objects readable by anyone | anonymous GET 200 (confirmed in phase 4 lesson verification) |
| public-access | `Principal: *` Allow on `bucket/*` | the whole bucket is world-readable | anonymous GET answers 200 (`docs/evidence/semantics.out`, confirmed) |
| presigned-urls | URLs that live for days, logged or shared | anyone with the link reads or overwrites the object | presigned GET works for the whole expiry (`docs/evidence/semantics.out`, confirmed) |
| encryption | SSE-C key lost or rotated without re-encrypting | objects unreadable forever | `InvalidArgument` without the key (`docs/evidence/semantics.out`, confirmed) |
| temporary-credentials | Long-lived keys copied to laptops and CI | keys live for years after people leave | key age (not confirmed: STS needs `rgw_sts_key` and roles; taught as judgment) |
| key-design | A sequential or date prefix receives all writes | throttling on stores that partition by prefix | 503 SlowDown under load (AWS documents it; RGW hashes keys across index shards, see `docs/evidence/features.out`) |
| tenancy-layout | Bucket per tenant past the bucket limit; one policy for every tenant past the policy size limit | CreateBucket TooManyBuckets; policy rejected | error code (`target/ceph/rgw-options.txt#rgw_user_max_buckets`; confirmed in lesson verification) |
| bucket-index | Millions of objects in one bucket on few shards | listings and writes slow down | `num_shards`, `num_objects` in bucket stats (`api:/admin/bucket?stats`, confirmed shard count) |
| listing-at-scale | A request path lists the bucket to find one object | latency grows with the bucket | LIST requests per user request (the lab's request tap) |
| consistency | Read-modify-write on a shared object by several workers | lost updates, no error | final body differs from the sum of updates (`docs/evidence/semantics.out`, confirmed) |
| cost-model | Versions, parts and requests ignored when sizing | bill several times the estimate | `api:/admin/usage`, bucket stats |
| compatibility | A feature assumed because AWS has it | errors or, worse, silent differences in production | `docs/evidence/features.out`, `docs/evidence/policy_conditions.out` (confirmed) |
| notifications | Notification consumer down or filter wrong | new objects never processed; no error anywhere | events delivered per filter (`docs/evidence/notifications.out`, confirmed) |
| parallelism | Threads exceed the connection pool, or one thread for millions of small objects | `Connection pool is full` warnings; hours-long jobs | requests in flight per run (the lab's request tap) |
| presigned-post | POST policy without a size range or key prefix | browsers upload anything, anywhere in the bucket | upload outside the policy accepted (confirmed in lesson verification) |
| small-objects | Millions of tiny objects written one request each | request costs and latency dominate | requests per byte (the lab's request tap) |
| archive-restore | A read from an archive tier without a restore | InvalidObjectState | not on the lab; deliberate gap |
| cluster-operations | Not this course's audience | n/a | deliberate gap |
| quotas | Writes past a quota | QuotaExceeded | error code (confirmed in lesson verification) |

## Observable surface

| Source | How to read it | Latency | Attribution |
|---|---|---|---|
| The store, through the S3 API | the checker reads as the run's own user, as the run's peer user and anonymously: listings, versions, configuration, object bodies and headers | immediate | buckets and users carry the run id (`run-<id>`) |
| RGW Admin Ops API | bucket stats (`rgw.main`, `rgw.multimeta`, `num_shards`), usage log, users, quotas | immediate (stats); usage log flushes every few seconds | per user (`run-<id>`) |
| The lab's request tap | a pass-through proxy between learner code and RGW: every request's method, operation, key, status, bytes, start and end time; it can answer 503 SlowDown on demand | immediate | the access key in the request's signature |
| Program output | stdout and stderr of the run | immediate | the run |
| Scenario services | `/_stats` and `/metrics` of the incident platform's apps; request-tap metrics per service | 15 s scrape | the service's own user |

## Deliberate gaps

| Concept | Reason |
|---|---|
| s3-select | Deprecated for new AWS customers and not something S3-compatible stores agree on. |
| website-hosting | Rarely what application teams need from a shared store; a CDN or web server does it. |
| requester-pays | AWS billing feature; meaningless on a private store. |
| archive-restore | AWS-specific (Glacier); cannot be shown on the lab. Mentioned in the storage-classes lesson as a vendor difference. |
| access-logging | Not supported by RGW 19.2 (`docs/evidence/notifications.out`); the usage log and the request tap cover what the course needs. |
| cluster-operations | Out of scope: this course is for the people who use the store, not the people who run it. |
