---
title: Endpoints, buckets and names
summary: Build the client with its endpoint, region and addressing spelled out, create two buckets, and handle a name the store refuses.
kind: code
minutes: 7
stage: happy
sources:
- "target/botocore/config.py#Config"
- "target/botocore/data/s3/service-2.json#CreateBucket"
- "target/ceph/rgw-options.txt#rgw_dns_name"
concepts: [endpoints-addressing, bucket-naming, credentials]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets: []
checks:
- id: photos
  type: objects
  title: "Bucket `<prefix>photos` exists and is yours"
  bucket: photos
  count: {min: 0}
  pass: "`photos` exists and you can list it as its owner."
  hint: "The bucket's full name is `BUCKET_PREFIX` followed by `photos`, with nothing in between."
- id: exports
  type: objects
  title: "Bucket `<prefix>exports` exists and is yours"
  bucket: exports
  count: {min: 0}
  pass: "`exports` exists and you can list it as its owner."
- id: path-style
  type: requests
  title: Both buckets were created with path-style requests the store accepted
  op: CreateBucket
  status: 200
  count: {min: 2}
  label: successful CreateBucket
  pass: Two CreateBucket requests reached the store path-style and were accepted.
  hint: Each bucket is one CreateBucket request sent with path-style addressing.
- id: refused
  type: requests
  title: The invalid name was sent to the store, and the store refused it
  op: CreateBucket
  status: 400
  count: {min: 1}
  label: refused (400) CreateBucket
  pass: The store answered the invalid name with 400.
  hint: Send the request with `<prefix>Q3_Exports` and let the store decide; botocore only rejects characters it cannot put in a URL.
- id: reported
  type: output
  title: Your program printed the error code the store answered
  contains: InvalidBucketName
  fail: The output does not name the error code the store answered for `Q3_Exports`.
  hint: "A refused request raises `botocore.exceptions.ClientError`; inspect `e.response['Error']['Code']`."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`boto3.client('s3', endpoint_url=..., region_name=..., config=Config(...))` overrides the environment and config files."
- "`Config(signature_version='s3v4', s3={'addressing_style': 'path'})` keeps the bucket in the URL path: `http://host:port/<bucket>/<key>`."
- "Catch `ClientError` around the invalid `create_bucket` call and print `e.response['Error']['Code']`."
---

`boto3.client("s3")` with no arguments worked in the previous lesson only
because the lab set every environment variable cleanly. Production is rarely
that tidy: a container might inherit another team's `AWS_*` variables, a laptop
might have `~/.aws/config` pointing at AWS, or one service might talk to two
different stores. If your client silently picks up the wrong defaults, it sends
requests to the wrong host or signs them for the wrong region—and you only find
out from an `InvalidAccessKeyId` error in production.

## Three settings decide where a request goes

When connecting to a specific store, spell out the three routing settings
explicitly:

```python
from botocore.config import Config
import boto3

s3 = boto3.client(
    "s3",
    endpoint_url="http://store.internal:7480",   # which store
    region_name="us-east-1",                     # which region to sign for
    config=Config(
        signature_version="s3v4",
        s3={"addressing_style": "path"},
    ),
)
```

| Setting | What it controls | Store differences to watch for |
|---|---|---|
| `endpoint_url` | Which server receives the HTTP request | Omitting it sends traffic to AWS (`s3.<region>.amazonaws.com`). Ceph RGW, StorageGRID, and MinIO always need an explicit URL. |
| `region_name` | The region baked into every SigV4 signature | A wrong region makes the store reject the signature. On AWS, it also chooses where the bucket lives. On this Ceph RGW, `us-east-1` signs cleanly, while passing `LocationConstraint` on `CreateBucket` fails with `IllegalLocationConstraintException` unless it matches the cluster's zonegroup (`default`). Leave `LocationConstraint` out unless your store requires it. |
| `addressing_style` | Whether the bucket name goes in the URL path or the hostname | See below—prefer setting `"path"` explicitly for private stores. |

Leave **credentials** out of your source code. Let the environment, a
credentials file, or your platform's secret store supply them so rotating keys
never requires a redeploy.

## Path-style vs. virtual-hosted addressing

There are two ways to put a bucket name into an HTTP URL:

```text
path-style      http://store.internal:7480/run-1a2b-photos/cat.jpg
virtual-hosted  http://run-1a2b-photos.store.internal:7480/cat.jpg
```

Virtual-hosted style puts the bucket name in the subdomain, which requires
wildcard DNS (`*.store.internal`) and server-side DNS configuration (such as
`rgw_dns_name` on Ceph RGW). AWS S3 uses virtual-hosted style by default, while
most private object stores use path-style.

Although newer versions of `botocore` default to path-style when `endpoint_url`
is set or when the host is an IP address, that default has changed across SDK
versions. Passing `addressing_style="path"` explicitly guarantees your client
will not break after an SDK upgrade.

## Bucket naming rules

Because a bucket name can appear in a hostname, S3 enforces DNS-like rules:

- 3 to 63 characters long
- lowercase letters, digits, hyphens (`-`), and dots (`.`) only
- must start and end with a letter or digit
- cannot be formatted like an IP address (such as `192.168.10.12`)

On AWS, bucket names are globally unique across all accounts in a partition. On
a private store, they are unique across the store (or per tenant on Ceph RGW).
Here is how this store responds to different names:

| Name | Result |
|---|---|
| `run-…-photos` | `200` created |
| `run-…-photos` again, as the owner | `200` no-op (idempotent) |
| `run-…-photos`, as another user | `409 BucketAlreadyExists` |
| uppercase, `_`, `..`, trailing `-`, 64 chars, or `192.168.10.12` | `400 InvalidBucketName` |
| a name containing `/` | never sent: `botocore` raises `ParamValidationError` locally |

Notice that most naming checks happen on the store, not in the SDK—and stores
can differ (for example, RGW has a `rgw_relaxed_s3_bucket_names` setting for
legacy uppercase names). Always let the store validate and handle the refusal
in your code.

## The task

This run starts with no buckets. Every bucket you create must start with the
prefix in `BUCKET_PREFIX` (`run-<id>-`) so the lab can track and clean it up.

1. Build the S3 client explicitly with `endpoint_url` from `AWS_ENDPOINT_URL`,
   `region_name` from `AWS_DEFAULT_REGION`, Signature Version 4, and path-style
   addressing.
2. Create `<prefix>photos` and `<prefix>exports`.
3. Attempt to create `<prefix>Q3_Exports`. Catch the store's refusal without
   crashing and print the error code it returned.

The checker verifies both buckets exist under your account and inspects the
request list for two accepted `CreateBucket` calls and one refused call.

## Common traps

- **Validating bucket names yourself and skipping the request.** A client-side
  regex only checks what *you* think the rules are, not what the store accepts.
  Send the request and handle `ClientError`.
- **Treating `BucketAlreadyExists` as success.** Re-creating a bucket you
  already own returns `200` here, but `409 BucketAlreadyExists` means *someone
  else* owns that name. Ignoring it would send your data to the wrong bucket or
  fail later with `AccessDenied`.
