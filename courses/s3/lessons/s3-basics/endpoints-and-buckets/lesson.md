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
  hint: Each bucket is one CreateBucket request, and the recorder reads the bucket from the URL path.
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
  hint: "A refused request raises `botocore.exceptions.ClientError`; the code is in `e.response['Error']['Code']`."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`boto3.client('s3', endpoint_url=..., region_name=..., config=Config(...))`: every argument you pass wins over the environment and config files."
- "`Config(s3={'addressing_style': 'path'})` keeps the bucket in the path: `http://host:port/<bucket>/<key>`."
- "Bucket names may hold lowercase letters, digits, hyphens and dots, 3 to 63 characters, starting and ending with a letter or digit."
---

`boto3.client("s3")` with no arguments worked in the first lesson because the
lab set everything in the environment. Your service will not always run in
such a friendly place: a container with another team's `AWS_*` variables, a
laptop whose `~/.aws/config` points at AWS, a job that talks to two stores. A
client that picks up whatever it finds talks to the wrong store, or signs for
the wrong region, and you find out from an `InvalidAccessKeyId` in production.
Spell out what matters.

### Three settings decide where a request goes

```python
s3 = boto3.client(
    "s3",
    endpoint_url="http://store.internal:7480",   # which store
    region_name="us-east-1",                     # which region to sign for
    config=Config(signature_version="s3v4",
                  s3={"addressing_style": "path"}),
)
```

- **Endpoint**: the URL of the store. Without one, boto3 talks to AWS
  (`s3.<region>.amazonaws.com`). Ceph RGW, StorageGRID and MinIO always need it.
- **Region**: part of every Signature Version 4 signature, so a wrong region
  makes the store refuse the signature. On AWS it is also where buckets live.
  On this RGW, the region boto3 signs for can be `us-east-1`, but the bucket's
  location is the zonegroup's name: `GetBucketLocation` answers `default`, and a
  `CreateBucket` with `LocationConstraint: eu-west-1` answered
  `IllegalLocationConstraintException`. Leave the location out unless your store
  asks for it.
- **Addressing style**: where the bucket name goes.

```text
path-style     http://store.internal:7480/run-1a2b-photos/cat.jpg
virtual-hosted http://run-1a2b-photos.store.internal:7480/cat.jpg
```

Virtual-hosted style needs DNS that resolves every `<bucket>.<host>` to the
store: a wildcard record, and on RGW a configured `rgw_dns_name` (empty in this
lab). AWS uses it by default and has announced the deprecation of path-style; most private
stores are set up for path-style. botocore 1.44, measured here, uses path-style
under the default `auto` when you give it an `endpoint_url`, and also when the
endpoint is an IP address even if you ask for `virtual`. With a host name and
`virtual`, it puts the bucket into the host name. Say `path` when your store
needs it, rather than relying on a default that changed between versions.

Credentials are the fourth setting, and the one you should *not* write in
code: leave the keys to the environment, a credentials file or the platform's
secret store, so rotating them does not mean redeploying.

### Bucket names

A bucket name is part of a URL and, in virtual-hosted style, of a host name.
So the rules are DNS rules: 3 to 63 characters; lowercase letters, digits,
hyphens and dots; starting and ending with a letter or digit; not shaped like
an IP address. On AWS a name is unique across every account in a partition; on
a private store, across the store (RGW: per tenant).

What this store answered, measured with names built on a run prefix:

| Name | Answer |
|---|---|
| `run-…-photos` | 200, created |
| `run-…-photos` again, as its owner | 200, nothing changes |
| `run-…-photos`, as another user | 409 `BucketAlreadyExists` |
| uppercase, underscore, `..`, trailing `-`, 64 characters, `192.168.10.12` | 400 `InvalidBucketName` |
| a name with `/` | never sent: botocore raises `ParamValidationError` |

Most names are judged by the store, not by the SDK, so the same name can be
accepted by one store and refused by another (RGW has
`rgw_relaxed_s3_bucket_names` for old names with uppercase letters). Your code
has to handle the refusal.

### The task

The lab gives this run no bucket. Every bucket your program creates must start
with the run's prefix, in `BUCKET_PREFIX` (`run-<id>-`), so the lab can find
and clean it up.

1. Build the client explicitly: endpoint from `AWS_ENDPOINT_URL`, region from
   `AWS_DEFAULT_REGION`, Signature Version 4 and path-style addressing.
2. Create `<prefix>photos` and `<prefix>exports`.
3. Try to create `<prefix>Q3_Exports`. Don't let the refusal crash the
   program: print the error code the store answered.

The checker lists both buckets as you, and reads your requests from the
recorder: two accepted `CreateBucket` requests, one refused.

### Common traps

- **Validating the name yourself and never sending it.** A regex in your code
  only says what *you* think the rules are. The check wants the store's answer.
- **Treating `BucketAlreadyExists` like success.** Creating a bucket you
  already own is harmless here (200), but `409 BucketAlreadyExists` means
  someone else owns that name: your data would not go where you think.
