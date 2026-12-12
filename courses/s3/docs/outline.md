# Course outline: S3 and object storage, for the people who build on it

Built from `docs/concept-map.md`. Every code lesson runs the learner's Python (boto3)
against the lab's real Ceph RGW 19.2.3 through the lab's request tap, and every check reads
what the store did: objects, versions and configuration through the S3 API, bucket stats
through RGW's Admin Ops API, and each request the program made through the tap. The
content is vendor-neutral; lessons say where AWS S3, Ceph RGW and StorageGRID differ.

## Tracks

| Track id | Title | For whom | Requires |
|---|---|---|---|
| s3-basics | S3 from zero | anyone who stores or reads data in a bucket from code | none |
| s3-data | Moving data | anyone who uploads or downloads large objects, or many of them | none |
| s3-versions | Versioning and lifecycle | anyone responsible for how long data lives, and for getting it back | none |
| s3-access | Access control | anyone who grants access to a bucket, shares objects or reviews policies | none |
| s3-design | Designing for scale | architects and senior engineers laying out buckets and keys for large systems | none |
| s3-incidents | Incidents | everyone who is called when "the storage" misbehaves; the capstone | victoriametrics |

## Lessons

Stage is one of `happy` (use it correctly), `options` (the settings people
use), `failure` (something breaks; fix or diagnose it), `judgment` (when to use
it, when not, what it costs) and `capstone` (incidents). Order lessons by stage.

### Module: s3-basics/model: Buckets, objects and keys

- **Assumes:** Python basics, HTTP status codes
- **Skip if:** you can explain why a "folder" can be listed but not fetched, and you page through listings without thinking about it

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-basics/first-object | Your first object | code | happy | 6 | object-model, object-crud, credentials | nothing | `target/botocore/data/s3/service-2.json#PutObject`, `target/botocore/data/s3/service-2.json#GetObject` | a program that writes an object and reads it back, configured from the environment | the object exists in the run's bucket with the expected body; the tap saw one PUT and one GET signed by the run's key |
| s3-basics/endpoints-and-buckets | Endpoints, buckets and names | code | happy | 7 | endpoints-addressing, bucket-naming, credentials | Your first object | `target/botocore/config.py#Config`, `target/botocore/data/s3/service-2.json#CreateBucket` | a client built explicitly (endpoint, region, path-style) that creates two buckets and handles an invalid name | both buckets exist and belong to the run's user; the tap saw path-style requests; the program reported InvalidBucketName for the bad name |
| s3-basics/metadata | Content type and metadata | code | options | 6 | metadata | Your first object | `target/botocore/data/s3/service-2.json#CopyObject`, `target/botocore/data/s3/service-2.json#MetadataDirective` | uploads with the right Content-Type and user metadata, and a fix for objects already stored wrong | every object's Content-Type and `x-amz-meta-*` headers as read back from the store; bodies unchanged |
| s3-basics/etags-and-conditions | ETags and conditional requests | code | options | 8 | etags, conditional-requests | Your first object | `target/botocore/data/s3/service-2.json#IfNoneMatch`, `target/botocore/data/s3/service-2.json#ETag` | a cached reader that revalidates with If-None-Match, and a create-only writer | the tap saw a 304 on revalidation; the second writer got 412 and the first body survived |
| s3-basics/keys-not-folders | Keys, prefixes and the folder illusion | code | failure | 8 | object-model, prefixes-delimiters | Your first object | `target/botocore/data/s3/service-2.json#ListObjectsV2`, `target/botocore/data/s3/service-2.json#CommonPrefix` | functions that list a "folder", its "subfolders" and count objects under it | printed counts and names match the seeded tree, including the trailing-slash and zero-byte-marker traps |
| s3-basics/pagination | Every page of a listing | code | failure | 7 | list-pagination, prefixes-delimiters | Keys, prefixes and the folder illusion | `target/botocore/data/s3/service-2.json#ListObjectsV2Output` | a total of object sizes under a prefix with 2,500 objects | the printed total equals the store's; the tap saw at least three listing requests |
| s3-basics/errors | 403, 404 and what they mean | code | failure | 7 | error-codes | Your first object | `target/botocore/data/s3/service-2.json#NoSuchKey`, `target/botocore/data/s3/service-2.json#NoSuchBucket` | a lookup that tells a missing key from a forbidden one and does not retry either | per-case classification printed for seeded cases; the tap saw no repeated request for a 4xx |
| s3-basics/deleting | Deleting many objects | code | failure | 6 | delete-semantics | Keys, prefixes and the folder illusion | `target/botocore/data/s3/service-2.json#DeleteObjects` | a cleanup of one prefix with 2,300 objects in batched requests | the prefix is empty, neighbours untouched; DeleteObjects requests ≤ 3, single DeleteObject requests 0 |
| s3-basics/basics-quiz | Reading the object model | quiz | judgment | 5 | object-model, prefixes-delimiters, error-codes, consistency | Keys, prefixes and the folder illusion | `target/botocore/data/s3/service-2.json#ListObjectsV2` | answers | answer key |

### Module: s3-data/large: Large objects

- **Assumes:** the object model
- **Skip if:** you have written a multipart upload by hand and know what happens to the parts when it fails

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-data/multipart | Multipart uploads by hand | code | happy | 9 | multipart-upload, etags | Your first object | `target/botocore/data/s3/service-2.json#CreateMultipartUpload`, `target/botocore/data/s3/service-2.json#CompleteMultipartUpload` | a 24 MiB upload in 8 MiB parts with create, upload part and complete | the object's size and `-3` ETag suffix; three UploadPart requests in the tap; no open uploads left |
| s3-data/transfer-manager | The transfer manager | code | options | 7 | transfer-manager, parallelism | Multipart uploads by hand | `target/boto3/s3/transfer.py#TransferConfig` | `upload_file` and `download_file` with a TransferConfig | parts of the chosen size; at least two parts in flight at once (tap); the downloaded file's hash |
| s3-data/abandoned-uploads | Uploads nobody finished | code | failure | 8 | incomplete-multipart, multipart-upload | Multipart uploads by hand | `target/botocore/data/s3/service-2.json#ListMultipartUploads`, `target/botocore/data/s3/service-2.json#AbortMultipartUpload` | an uploader that aborts on failure, and a sweep that aborts stale uploads | no incomplete uploads remain (ListMultipartUploads and `rgw.multimeta` in bucket stats); the good upload completed |

### Module: s3-data/reading: Reading efficiently

- **Assumes:** the object model
- **Skip if:** you read only the bytes you need and never hold a large object in memory

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-data/ranged-reads | Reading part of an object | code | options | 6 | ranged-gets | Your first object | `target/botocore/data/s3/service-2.json#Range` | a reader that fetches a file's header and last records only | printed values are correct; bytes sent by the store (tap) under 5% of the object |
| s3-data/parallel-download | Parallel ranged downloads | code | options | 8 | ranged-gets, parallelism | Reading part of an object | `target/botocore/data/s3/service-2.json#Range`, `target/botocore/config.py#Config` | a 32 MiB download in concurrent ranges, reassembled and verified | the printed SHA-256 matches; at least eight ranged GETs, at least four in flight at once |
| s3-data/streaming | Processing without loading it all | code | failure | 7 | streaming | Reading part of an object | `target/botocore/data/s3/service-2.json#GetObjectOutput` | a line-by-line aggregation of a CSV larger than the run's memory limit | the printed aggregate matches; the program exits 0 under the memory limit |

### Module: s3-data/integrity: Integrity, copies and retries

- **Assumes:** the object model
- **Skip if:** your uploads carry checksums, your renames never download, and your client retries 503s with backoff

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-data/copy-and-rename | Copying and "renaming" | code | options | 7 | server-side-copy, no-rename | Keys, prefixes and the folder illusion | `target/botocore/data/s3/service-2.json#CopyObject`, `target/botocore/data/s3/service-2.json#UploadPartCopy` | a prefix "rename" with server-side copies and a batched delete | new keys hold the same ETags, old prefix empty; the tap saw CopyObject requests and no GetObject |
| s3-data/checksums | Checksums end to end | code | failure | 7 | checksums, etags | Your first object | `target/botocore/data/s3/service-2.json#ContentMD5`, `target/botocore/data/s3/service-2.json#ChecksumAlgorithm` | uploads with Content-MD5 and a stored SHA-256, and a reader that verifies | every stored object carries a matching `sha256` metadata value; the corrupted input was refused (BadDigest) and reported, not stored |
| s3-data/retries | Retrying 503 SlowDown | code | failure | 8 | retries-backoff | Your first object | `target/botocore/retries/standard.py#RetryPolicy`, `target/botocore/data/_retry.json` | a client configured to retry throttling with backoff | all 150 objects stored although the tap answered 503 SlowDown to a third of requests; retries spaced out (tap timings) |
| s3-data/data-quiz | Limits and choices for moving data | quiz | judgment | 5 | multipart-upload, transfer-manager, server-side-copy, retries-backoff | Multipart uploads by hand | `target/boto3/s3/transfer.py#TransferConfig` | answers | answer key |

### Module: s3-versions/versioning: Versions and delete markers

- **Assumes:** the object model
- **Skip if:** you can restore a deleted object without re-uploading it and know what versioning costs

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-versions/enable-versioning | Turning versioning on | code | happy | 6 | versioning | Your first object | `target/botocore/data/s3/service-2.json#PutBucketVersioning`, `target/botocore/data/s3/service-2.json#ListObjectVersions` | versioning enabled, three writes of one key, the first version read back | versioning `Enabled`; three versions of the key; the printed first body matches |
| s3-versions/undelete | Undeleting with delete markers | code | failure | 7 | delete-markers, versioning | Turning versioning on | `target/botocore/data/s3/service-2.json#DeleteMarker` | a restore of a "deleted" prefix by removing delete markers | every object current again with its original version id; no new versions; no delete markers left |
| s3-versions/version-cost | What old versions cost | code | judgment | 6 | noncurrent-cost | Turning versioning on | `target/botocore/data/s3/service-2.json#ListObjectVersions` | a report of current and noncurrent bytes per prefix | printed numbers equal the store's within 1% |

### Module: s3-versions/lifecycle: Lifecycle (ILM) rules

- **Assumes:** versions and delete markers
- **Skip if:** you have written lifecycle rules for a versioned bucket and checked what they deleted

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-versions/first-rule | Your first lifecycle rule | code | happy | 7 | lifecycle-rules | Your first object | `target/botocore/data/s3/service-2.json#LifecycleRule`, `target/ceph/rgw-options.txt#rgw_lc_debug_interval` | an Expiration rule for one prefix | after three lab days, `tmp/` is empty and every other object remains |
| s3-versions/filters | Filters: prefix, tags and size | code | options | 8 | lifecycle-rules | Your first lifecycle rule | `target/botocore/data/s3/service-2.json#LifecycleRuleFilter`, `target/botocore/data/s3/service-2.json#LifecycleRuleAndOperator` | rules that combine prefix, tag and size | after the wait, exactly the objects matching each rule are gone |
| s3-versions/abort-rule | Cleaning up abandoned uploads | code | options | 5 | abort-mpu-rule, incomplete-multipart | Your first lifecycle rule | `target/botocore/data/s3/service-2.json#AbortIncompleteMultipartUpload` | an AbortIncompleteMultipartUpload rule | seeded open uploads are gone after the wait; completed objects remain |
| s3-versions/lifecycle-versioned | Lifecycle in a versioned bucket | code | failure | 9 | lifecycle-versioned, noncurrent-cost, delete-markers | Your first lifecycle rule, Undeleting with delete markers | `target/botocore/data/s3/service-2.json#NoncurrentVersionExpiration`, `target/botocore/data/s3/service-2.json#ExpiredObjectDeleteMarker` | rules that free the space, not only hide the objects | after the wait, `logs/` has no versions and no delete markers; `reports/` keeps its current versions |
| s3-versions/transitions | Storage classes and transitions | code | failure | 7 | storage-classes | Your first lifecycle rule | `target/botocore/data/s3/service-2.json#Transition`, `deploy/store/ceph-lab.sh` | a transition rule to the lab's `COLD` class | after the wait, `archive/` objects report storage class `COLD`; others `STANDARD`; bodies readable |
| s3-versions/rule-review | Reviewing lifecycle rules | quiz | failure | 6 | lifecycle-rules, lifecycle-versioned | Your first lifecycle rule | `target/botocore/data/s3/service-2.json#LifecycleExpiration` | answers | answer key |

### Module: s3-versions/retention: Retention and protection

- **Assumes:** versions and delete markers
- **Skip if:** you know the difference between governance and compliance mode and what replication does not protect against

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-versions/object-lock | Object Lock and legal holds | code | failure | 8 | object-lock, versioning | Turning versioning on | `target/botocore/data/s3/service-2.json#PutObjectLockConfiguration`, `target/botocore/data/s3/service-2.json#PutObjectLegalHold` | a locked bucket with default governance retention and one legal hold | deleting a protected version is refused (the checker tries); the legal hold is on; retention mode is GOVERNANCE |
| s3-versions/protection-quiz | What protects you from a bad delete | quiz | failure | 5 | replication, object-lock, versioning | Turning versioning on | `target/botocore/data/s3/service-2.json#PutBucketReplication` | answers | answer key |

### Module: s3-access/policies: Policies

- **Assumes:** the object model, JSON
- **Skip if:** you write bucket and identity policies with conditions and can explain why a request was denied

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-access/bucket-policy | Your first bucket policy | code | happy | 8 | bucket-policy, policy-evaluation | Your first object | `target/botocore/data/s3/service-2.json#PutBucketPolicy` | a policy giving a second user read access to `reports/` | as the peer user, the checker can read `reports/` and cannot read `payroll/` or write |
| s3-access/identity-policies | Identity policies for applications | code | options | 8 | policy-evaluation, prefix-access | Your first bucket policy | `target/botocore/data/iam/service-2.json#PutUserPolicy`, `target/botocore/data/iam/service-2.json#CreateAccessKey` | IAM users and policies in the run's account: an ingest user that can only write `incoming/` | as the ingest user, the checker can write `incoming/` and cannot read it or touch other prefixes |
| s3-access/list-and-get | Listing versus reading | code | failure | 7 | bucket-policy, policy-conditions | Your first bucket policy | `target/botocore/data/s3/service-2.json#ListObjectsV2` | a policy that lets the peer list `reports/` only | the peer's listing of `reports/` succeeds, of the bucket root and `payroll/` is denied |
| s3-access/explicit-deny | When a Deny wins | code | failure | 7 | policy-evaluation | Your first bucket policy | `target/botocore/data/s3/service-2.json#GetBucketPolicy` | a fixed policy where a broad Deny blocked a needed Allow | the peer can read `shared/`; the Deny still blocks deletes for everyone but the owner |
| s3-access/tenant-prefixes | One bucket, many tenants | code | failure | 8 | prefix-access, tenancy-layout | Identity policies for applications | `target/botocore/data/iam/service-2.json#PutUserPolicy` | per-tenant policies for two tenant users sharing a bucket | each tenant reads and lists only its own prefix; cross-tenant reads and listings are denied |
| s3-access/conditions | Conditions and testing your Deny | code | failure | 9 | policy-conditions, compatibility | When a Deny wins | `target/botocore/data/s3/service-2.json#ServerSideEncryption` | a Deny that requires encryption on upload, and a test that proves it | the checker's unencrypted PUT is denied and its encrypted PUT allowed; the program's own test output agrees |
| s3-access/public-by-accident | A bucket that went public | code | failure | 7 | public-access, acls-legacy | Your first bucket policy | `target/botocore/data/s3/service-2.json#PutObjectAcl`, `target/botocore/data/s3/service-2.json#PutPublicAccessBlock` | a bucket closed to anonymous readers while the partner user keeps access | anonymous GETs of every object answer 403; the peer still reads |

### Module: s3-access/sharing: Sharing without sharing keys

- **Assumes:** policies
- **Skip if:** you hand out presigned URLs and POST policies with tight limits, and browsers upload straight to your store

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-access/presigned-get | Presigned downloads | code | happy | 6 | presigned-urls | Your first object | `target/botocore/signers.py#generate_presigned_url` | a 20-second presigned GET URL printed for one object | the URL works now, does not work for another key, and fails after it expires |
| s3-access/presigned-put | Presigned uploads | code | options | 6 | presigned-urls | Presigned downloads | `target/botocore/signers.py#generate_presigned_url` | a presigned PUT bound to a content type | the checker's upload with that type succeeds, with another type fails, and the URL cannot read |
| s3-access/presigned-post | Browser uploads with a POST policy | code | failure | 8 | presigned-post, cors | Presigned uploads | `target/botocore/signers.py#generate_presigned_post`, `target/botocore/data/s3/service-2.json#PutBucketCors` | a POST policy (prefix, size range, content type) and a CORS rule for the web app's origin | the checker's POST within limits succeeds; oversize, outside the prefix or the wrong type fails; the preflight from the app's origin is allowed |
| s3-access/encryption | Encryption at rest | code | failure | 7 | encryption | Your first object | `target/botocore/data/s3/service-2.json#SSECustomerKey`, `target/botocore/data/s3/service-2.json#SSEKMSKeyId` | an SSE-KMS object and an SSE-C object | the store reports `aws:kms` with the lab key; the SSE-C object is unreadable without its key |
| s3-access/access-quiz | When keys leak | quiz | failure | 5 | credentials, temporary-credentials, acls-legacy | Your first bucket policy | `target/botocore/data/sts/service-2.json#AssumeRole` | answers | answer key |

### Module: s3-design/layout: Buckets and keys

- **Assumes:** the object model, listing
- **Skip if:** you have designed key schemes for billions of objects on more than one store

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-design/find-without-listing | Finding objects without listing | code | failure | 8 | listing-at-scale, key-design | Every page of a listing | `target/botocore/data/s3/service-2.json#ListObjectsV2` | a lookup by invoice id rebuilt on deterministic keys and a manifest | all 50 lookups correct; listing requests ≤ 1 (tap) |
| s3-design/small-objects | Many small objects | code | failure | 8 | small-objects, cost-model | Your first object | `target/botocore/data/s3/service-2.json#PutObject` | 6,000 events written as hourly batch objects instead of one each | every event present when the batches are read back; PUT requests ≤ 30 |
| s3-design/key-design | Key names and how stores spread them | quiz | judgment | 7 | key-design, bucket-index, compatibility | Keys, prefixes and the folder illusion | `target/ceph/rgw-options.txt#rgw_max_objs_per_shard`, `target/ceph/rgw-options.txt#rgw_dynamic_resharding` | answers | answer key |
| s3-design/layout-quiz | Bucket per tenant or prefix per tenant | quiz | judgment | 6 | tenancy-layout, cost-model | One bucket, many tenants | `target/ceph/rgw-options.txt#rgw_user_max_buckets` | answers | answer key |

### Module: s3-design/throughput: Throughput

- **Assumes:** the object model
- **Skip if:** you size thread pools and connection pools for S3 and handle throttling under load

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-design/parallel-uploads | Parallel uploads | code | happy | 8 | parallelism | Your first object | `target/botocore/config.py#Config` | 400 uploads through a thread pool with a matching connection pool | every object stored; at least eight requests in flight (tap); no connection-pool warning on stderr |
| s3-design/throttled-at-scale | Throttled at scale | code | failure | 8 | retries-backoff, parallelism, key-design | Parallel uploads, Retrying 503 SlowDown | `target/botocore/retries/adaptive.py`, `target/botocore/retries/throttling.py` | a bulk loader that backs off when the gateway sheds load | every object stored; the share of 503 answers stays under a third once the client adapts (tap) |

### Module: s3-design/coordination: Consistency and events

- **Assumes:** the object model
- **Skip if:** you never read-modify-write a shared object and you react to new objects with notifications

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-design/lost-updates | Concurrent writers | code | failure | 8 | consistency, conditional-requests | ETags and conditional requests | `target/botocore/data/s3/service-2.json#IfNoneMatch` | four workers that record 400 events without losing any | the events read back total 400; no worker's write was lost |
| s3-design/notifications | Reacting to new objects | code | failure | 8 | notifications | Your first object | `target/botocore/data/s3/service-2.json#PutBucketNotificationConfiguration`, `target/botocore/data/sns/service-2.json#CreateTopic` | a topic pushing to the lab's webhook and a notification for new `.jpg` files under `images/` | the webhook received exactly the matching uploads, once each |
| s3-design/know-your-store | Knowing your store | code | judgment | 8 | compatibility, cost-model, quotas | Your first object | `docs/evidence/features.py`, `api:/admin/bucket?stats` | a probe that reports which features this store supports | every reported answer matches what the checker sees the store do |

### Module: s3-incidents/oncall: Incidents on the document platform

- **Assumes:** the tracks the incident names
- **Skip if:** never: this is the capstone

| id | Title | Kind | Stage | Min | Concepts | Assumes | Sources | Learner produces | Checks observe |
|---|---|---|---|---|---|---|---|---|---|
| s3-incidents/vanishing-documents | Documents that vanish | incident | capstone | 15 | lifecycle-rules, lifecycle-versioned, presigned-urls | Your first lifecycle rule | `scenarios/docshare/app.py`, `metric:s3tap_requests_total` | answers and a query | answer key, fault start, live query |
| s3-incidents/bill-without-objects | Storage up, objects flat | incident | capstone | 15 | incomplete-multipart, abort-mpu-rule, cost-model | Uploads nobody finished | `scenarios/docshare/app.py`, `metric:s3_bucket_incomplete_uploads` | answers and a query | answer key, fault start, live query |
| s3-incidents/thumbnails-stalled | Thumbnails stopped | incident | capstone | 15 | bucket-policy, policy-evaluation, error-codes | When a Deny wins | `scenarios/docshare/app.py`, `metric:s3tap_requests_total` | answers and a query | answer key, fault start, live query |
| s3-incidents/slow-reports | Reports getting slower | incident | capstone | 15 | listing-at-scale, list-pagination, bucket-index | Finding objects without listing | `scenarios/docshare/app.py`, `metric:s3tap_requests_total` | answers and a query | answer key, fault start, live query |
| s3-incidents/growing-bucket | A bucket that keeps growing | incident | capstone | 15 | noncurrent-cost, versioning | What old versions cost | `scenarios/docshare/app.py`, `metric:s3_bucket_versions` | answers and a query | answer key, fault start, live query |
| s3-incidents/upload-errors | Upload errors after an upgrade | incident | capstone | 15 | retries-backoff | Retrying 503 SlowDown | `scenarios/docshare/app.py`, `metric:s3tap_requests_total` | answers and a query | answer key, fault start, live query |

## Capstone incidents

The scenario is **docshare**, a small document platform on the lab store: `uploads` (an API
that stores documents, multipart for large ones), `thumbnailer` (renders previews of new
documents), `reports` (a batch job that totals each tenant's documents), `links` (hands out
presigned download URLs) and `retention` (applies the platform's lifecycle and bucket
settings). Each service has its own RGW user, and every request goes through the request
tap, which exports per-service metrics to VictoriaMetrics.

| id | Symptom brief | Hidden fault | Fault | Misleading symptom | Signals | When / where / what | Evidence |
|---|---|---|---|---|---|---|---|
| s3-incidents/vanishing-documents | "#support: customers say download links to older documents give 'NoSuchKey'. New uploads work. Did the link expiry change?" | the retention job applied a lifecycle rule whose filter lost its prefix: every document expires after two days, not only `tmp/` | `lifecycle-everything` | the errors come from `links`, and look like presigned URLs expiring | `metric:s3tap_requests_total`, `metric:s3_bucket_objects` | start: rule applied; where: the `docs` bucket's lifecycle configuration (rule `expire-scratch`); what: an empty filter matches every key | `sum by (service) (rate(s3tap_requests_total{code="404"}[1m]))` rises for `links` |
| s3-incidents/bill-without-objects | "#finance: storage on the docs cluster went up 40% this week but the document count is flat. Is thumbnailing writing huge previews?" | uploads switched to multipart with a part size that fails on the last part; each failure leaves its parts behind because nobody aborts | `orphan-parts` | thumbnails are the obvious large writer | `metric:s3_bucket_incomplete_uploads`, `metric:s3tap_requests_total` | start: the uploads change; where: open multipart uploads in `docs`; what: incomplete uploads never aborted, no abort rule | `max(s3_bucket_incomplete_uploads{bucket="docs"})` keeps rising |
| s3-incidents/thumbnails-stalled | "#product: previews stopped appearing for new documents around lunchtime. Three deploys went out this morning: links, reports and a bucket policy update." | the bucket policy update added a Deny on `docs/*` for the thumbnailer meant for `docs/private/*` | `policy-deny` | the thumbnailer's queue grows, so it looks slow, not denied | `metric:s3tap_requests_total` | start: policy change; where: the `docs` bucket policy; what: an explicit Deny wins over the Allow | `sum by (service, code) (rate(s3tap_requests_total{service="thumbnailer"}[1m]))` shows 403 |
| s3-incidents/slow-reports | "#data: the nightly tenant report took 4 minutes last week and 40 now. Nothing changed in the report job." | a config change dropped the tenant prefix from the report's listing: every tenant's run lists the whole bucket | `list-everything` | the store looks slow, and the bucket is bigger than last week | `metric:s3tap_requests_total`, `metric:s3tap_request_seconds` | start: config change; where: `reports` listing requests; what: listing without a prefix pages through every key per tenant | `sum by (service) (rate(s3tap_requests_total{op="ListObjectsV2"}[1m]))` far higher for `reports` |
| s3-incidents/growing-bucket | "#platform: the `state` bucket grows by thousands of objects an hour, but the app only keeps one small file per tenant." | versioning was turned on for the bucket where `uploads` rewrites each tenant's index file several times a second; every rewrite keeps a noncurrent version, and no lifecycle rule removes them | `versioned-rewrites` | the object count in listings stays the same | `metric:s3_bucket_versions`, `metric:s3_bucket_objects` | start: versioning enabled; where: the `state` bucket; what: noncurrent versions accumulating | `deriv(s3_bucket_versions{bucket="state"}[5m]) > 0` while `s3_bucket_objects` is flat |
| s3-incidents/upload-errors | "#support: about one in ten uploads fails with 'please try again'. It started after the client library upgrade, but only under load. Network team says the links are fine." | the gateway sheds load with 503 SlowDown during peaks; the upgraded uploads client was configured with retries off | `slowdown`, `no-retries` | it looks like a network or library bug | `metric:s3tap_requests_total` | start: retries turned off; where: the `uploads` service's client; what: 503 SlowDown not retried | `sum by (service) (rate(s3tap_requests_total{code="503"}[1m]))` for `uploads`, with no repeated requests |

## Decisions

- **Ceph RGW 19.2.3 is the lab store; the content is vendor-neutral.** The audience runs Ceph RGW and StorageGRID. Lessons teach the S3 API, then say what differs on AWS S3, RGW and StorageGRID, and show how to find out on your own store (`s3-design/know-your-store`). Claims about AWS and StorageGRID that the lab cannot show are stated as what their documentation says, never as measured.
- **Python and boto3 for every code lesson.** Learners write `boto3.client("s3")` and the lab configures it through the standard environment variables (`AWS_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_DEFAULT_REGION`) and a config file for path-style addressing, so code they write works unchanged against any store.
- **A request tap stands between learner code and RGW.** It forwards requests untouched (signatures stay valid) and records each one, so checks grade behaviour: how many listing requests, parts in flight, bytes read, retries and their spacing. It also injects 503 SlowDown, because RGW 19.2's per-user rate limits are not enforced (`docs/evidence/throttling.out`).
- **A lifecycle "day" is 10 seconds** (`rgw_lc_debug_interval`). Lifecycle checks wait several lab days after the program exits; lessons say so.
- **IAM accounts for identity policies.** Ceph Squid's accounts give each run an account root and IAM users, so identity policies are real, not simulated (`docs/evidence/iam_accounts.out`).
- **STS, replication and archive tiers are taught as judgment** (quizzes), not labs: the lab is one site without an STS key or an archive tier.
- **`acls-legacy`** is taught inside `s3-access/public-by-accident` and the access quiz, not in a lesson of its own: new designs should not use ACLs.
- **Incidents use VictoriaMetrics**, already part of the Benchtop stack, scraping the request tap and the scenario's bucket exporter.
