---
title: 403, 404 and what they mean
summary: Tell a missing key from a missing bucket and from a forbidden object, and stop retrying answers that will never change.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#NoSuchKey"
- "target/botocore/data/s3/service-2.json#NoSuchBucket"
- "target/botocore/data/s3/service-2.json#HeadObject"
concepts: [error-codes]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: shared/q3.csv, body: "quarter,revenue\nq3,48200\n"}
    - {key: private/salaries.csv, body: "name,salary\n..."}
    policy:
      Version: "2012-10-17"
      Statement:
      - {Sid: PeerReadsShared, Effect: Allow, Principal: {AWS: ["{peer}"]}, Action: ["s3:GetObject"], Resource: ["arn:aws:s3:::{bucket}/shared/*"]}
      - {Sid: PeerLists, Effect: Allow, Principal: {AWS: ["{peer}"]}, Action: ["s3:ListBucket"], Resource: ["arn:aws:s3:::{bucket}"]}
checks:
- id: missing
  type: output
  title: "A key that doesn't exist is reported as `missing`"
  regex: "^data/shared/q5\\.csv: missing$"
  fail: "The line for `data/shared/q5.csv` does not say `missing`; the store answered 404 NoSuchKey for it."
  pass: "`data/shared/q5.csv: missing`."
- id: forbidden
  type: output
  title: "An object the peer may not read is reported as `forbidden`"
  regex: "^data/private/salaries\\.csv: forbidden$"
  fail: "The line for `data/private/salaries.csv` does not say `forbidden`; the store answered 403 AccessDenied for it."
  pass: "`data/private/salaries.csv: forbidden`."
  hint: "403 says nothing about whether the object exists. It says you may not know."
- id: no-bucket
  type: output
  title: "A bucket that doesn't exist is reported as `no-bucket`"
  regex: "^archive/shared/q3\\.csv: no-bucket$"
  fail: "The line for `archive/shared/q3.csv` does not say `no-bucket`. The bucket was never created."
  pass: "`archive/shared/q3.csv: no-bucket`."
  hint: Both missing cases are 404. The error code in the response body tells them apart, and a HEAD response has no body.
- id: found
  type: output
  title: "The object that exists is still reported as `found`"
  regex: "^data/shared/q3\\.csv: found$"
  fail: "The line for `data/shared/q3.csv` does not say `found`, and the peer may read it."
  pass: "`data/shared/q3.csv: found`."
- id: no-retry
  type: requests
  title: Each failing lookup made one request, not several
  op: [GetObject, HeadObject]
  status: {gte: 400, lt: 500}
  count: 3
  label: 4xx-answered GetObject/HeadObject
  pass: Three failing lookups, three requests answered 4xx, no repeats.
  hint: A 403 or 404 is the store's final answer about this request. Asking again gets the same answer, later.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "The code is in `e.response['Error']['Code']`: `NoSuchKey`, `NoSuchBucket`, `AccessDenied`, ..."
- "`head_object` fails with codes `404` and `403`, because a HEAD response has no body to carry the error code."
- "botocore already retries throttling and 5xx errors on its own; it never retries a 403 or a 404, and neither should a loop of yours."
---

A service asks the store for `invoices/INV-1042.pdf`. When the lookup fails, it
displays "not found" and prompts the user to re-upload the invoice. In reality,
the object was there all along: the service's credentials had lost read access,
and the store answered **403**, not 404. Meanwhile, another service retries
every failed lookup three times "just to be safe," turning every missing key or
permission bug into 4× the request load and extra latency.

## Status codes and error codes

Every failed S3 `GET` or `PUT` returns an HTTP status code plus an XML body
with a specific error **code**:

```xml
<Error><Code>NoSuchKey</Code><BucketName>run-…-data</BucketName>…</Error>
```

| Status | Code | Meaning | Retry? |
|---|---|---|---|
| 404 | `NoSuchKey` | the bucket exists, but no object has this key | no |
| 404 | `NoSuchBucket` | no bucket with this name exists | no |
| 403 | `AccessDenied` | you lack permission (whether the object exists or not) | no |
| 403 | `SignatureDoesNotMatch`, `InvalidAccessKeyId` | bad secret key, wrong key id, or skewed clock | no |
| 400 | `InvalidBucketName`, `InvalidArgument`, … | malformed request | no |
| 503 | `SlowDown` | the store is shedding load | yes, with backoff |
| 500 | `InternalError` | transient store failure | yes, with backoff |

The split is clean: **4xx** responses are definite answers that will not change
until something else changes (an object is uploaded, a policy is updated).
**5xx** responses are transient store failures, and `botocore` already retries
them (including `503 SlowDown`) automatically. Writing your own retry loop
around every exception just amplifies 4xx bugs.

In `boto3`, both arrive as `botocore.exceptions.ClientError`. Inspect the code
and re-raise anything you do not explicitly handle:

```python
except ClientError as e:
    code = e.response["Error"]["Code"]
    if code == "NoSuchKey":
        return "missing"
    raise
```

## Why `HEAD` cannot tell `NoSuchKey` from `NoSuchBucket`

HTTP `HEAD` responses never carry a body, so a failed `HeadObject` has no XML
error document for `boto3` to parse. Instead, `e.response["Error"]["Code"]` is
just `"404"` or `"403"`. Calling `head_object` on a key in a nonexistent bucket
looks identical to a missing key in an existing bucket. When you need to tell
those two 404s apart, use `get_object` (or check the bucket separately).

## Why a missing key sometimes returns 403

If a user has `s3:GetObject` on a prefix *without* `s3:ListBucket` on the
bucket, requesting a nonexistent key returns **403 AccessDenied** rather than
**404 NoSuchKey**. Saying "that key does not exist" leaks information about
which keys are in the bucket—and `s3:ListBucket` is the permission that guards
that knowledge. Once the user also has `s3:ListBucket`, missing keys return a
clean **404 NoSuchKey**. Both AWS S3 and Ceph RGW follow this rule.

In this lab, the peer user has `s3:ListBucket` on the bucket and `s3:GetObject`
on `shared/*`. As a result, a missing key under `shared/` returns `404
NoSuchKey`, while anything under `private/` returns `403 AccessDenied` whether
or not an object exists there.

## The task

The program looks up four objects as the peer and prints one line per lookup in
the form `<bucket>/<key>: <result>`, where `<result>` is `found`, `missing`
(no such key), `no-bucket` (no such bucket), or `forbidden`.

The starter retries every failure three times and labels every error `missing`.
Fix `lookup` so that it distinguishes all four outcomes in a single request per
lookup and re-raises any unexpected error instead of swallowing it.

The checker verifies your output lines and checks the request list to ensure
each failing lookup sent only one 4xx request.

## Common traps

- **Treating 403 as "not found".** The object may exist; the caller simply
  cannot access it. Surface permission failures distinctly so users do not
  re-upload or assume data loss.
- **Using `head_object` to classify 404s.** Without a response body, `HEAD`
  cannot distinguish `NoSuchKey` from `NoSuchBucket`.
- **Retrying 4xx errors.** The store's answer will not change, and extra
  attempts waste latency, rate limits, and request budget.
