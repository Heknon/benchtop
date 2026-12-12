---
title: Conditions and testing your Deny
summary: A Deny meant to refuse unencrypted uploads lets them all through; prove it with a test, then fix the condition.
kind: code
minutes: 9
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ServerSideEncryption"
- "target/botocore/data/s3/service-2.json#PutBucketPolicy"
- "docs/evidence/engine_spike.py"
- "docs/evidence/policy_conditions.py"
concepts: [policy-conditions, compatibility]
assumes: [When a Deny wins]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: uploads/2026-12-11.csv, body: "id,amount\n1,10\n", sse: "aws:kms"}
checks:
- id: unencrypted-denied
  type: access
  title: An upload without encryption is refused
  attempts:
  - {as: peer, op: put, key: uploads/plain.csv, expect: deny, fail: "The peer uploaded `uploads/plain.csv` without any encryption header, and the store accepted it. The Deny did not match this request."}
  hint: What value does a condition key have when the request does not carry that header at all? Run your own test and look.
- id: encrypted-allowed
  type: access
  title: An upload with SSE-KMS is still allowed
  attempts:
  - {as: peer, op: put, key: uploads/encrypted.csv, sse: "aws:kms", expect: allow, fail: "The peer could not upload with `ServerSideEncryption=aws:kms` and the lab key: the Deny now refuses correct uploads too."}
- id: test-unencrypted
  type: output
  title: Your test reports the unencrypted upload as denied
  regex: "^unencrypted upload: denied"
  fail: "No line `unencrypted upload: denied` in the output. Print what your test observed, as `unencrypted upload: allowed` or `unencrypted upload: denied`."
- id: test-encrypted
  type: output
  title: Your test reports the encrypted upload as allowed
  regex: "^encrypted upload: allowed"
  fail: "No line `encrypted upload: allowed` in the output. Print what your test observed, as `encrypted upload: allowed` or `encrypted upload: denied`."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Write the test first: as the peer, `put_object` once without encryption and once with `ServerSideEncryption='aws:kms', SSEKMSKeyId='lab-key'`, and print what happened."
- "`StringNotEquals` compares the key's value with yours. A request without the header gives it nothing to compare."
- "The `Null` operator tests whether a key is present: `{\"Null\": {\"<key>\": \"true\"}}` matches when it is absent."
---

Security asked for a guardrail: reject any upload to `uploads/` that is not
encrypted with the platform's KMS key. Someone copied the standard AWS policy,
deployed it, and closed the ticket:

```json
{
  "Sid": "DenyUnencryptedUploads",
  "Effect": "Deny",
  "Principal": "*",
  "Action": "s3:PutObject",
  "Resource": "arn:aws:s3:::<bucket>/uploads/*",
  "Condition": {"StringNotEquals": {"s3:x-amz-server-side-encryption": "aws:kms"}}
}
```

Nobody tested an unencrypted upload. On this Ceph RGW store, unencrypted
uploads sail right through.

## How conditions handle missing headers

A **condition** restricts a statement using context keys from the caller
(`aws:SourceIp`, `aws:SecureTransport`) or request (`s3:prefix`,
`s3:x-amz-server-side-encryption`):

```text
"Condition": { "<operator>": { "<key>": "<value or list>" } }
```

| Operator | Matches when |
|---|---|
| `StringEquals` / `StringNotEquals` | the key's value is / is not one of the listed values |
| `StringLike` | the value matches a wildcard pattern (`*`, `?`) |
| `Bool` | the value is `"true"` / `"false"` |
| `IpAddress` / `NotIpAddress` | the source IP is / is not inside a CIDR range |
| `Null` | `"true"`: the key is **absent** from the request; `"false"`: it is present |

The subtle case is an **absent** header. A plain upload sends no
`x-amz-server-side-encryption` header at all, so the condition key has no
value. Stores diverge here:

- **AWS S3** evaluates `StringNotEquals` as **true** when the key is missing,
  so the policy above blocks unencrypted uploads on AWS.
- **Ceph RGW 19.2** evaluates `StringNotEquals` as **false** when the key is
  missing—so the Deny silently never fires on plain uploads!

To block missing headers reliably across stores, use the **`Null`** operator
(`{"Null": {"s3:x-amz-server-side-encryption": "true"}}`).

> [!IMPORTANT]
> **Multiple operators inside one `Condition` block are ANDed together.** If
> you add `"Null"` *next to* `"StringNotEquals"` in the same statement, *both*
> must be true for the Deny to fire—which fails on Ceph RGW whenever the header
> is missing. Either replace the condition with `"Null"` (to block missing
> headers) or use **two separate Deny statements** (one with `Null` for missing
> headers, one with `StringNotEquals` for wrong encryption types).

A policy copied from AWS docs is only a hypothesis until you test it on your
target store. Always test both sides: the forbidden request must fail, and the
legitimate request must still succeed.

## Common traps

- **Putting `Null` and `StringNotEquals` in the same `Condition` block.**
  Conditions in one statement are ANDed, so `StringNotEquals` still prevents
  the Deny from firing on missing headers here. Use separate statements or
  replace the condition.
- **Trusting the policy JSON without running a negative test.** A store will
  happily save a Deny that never triggers.
- **Testing only the blocked case.** A broken Deny that blocks *everything*
  passes the unencrypted test—verify encrypted uploads still succeed too.

## The task

The starter attaches the broken Deny above alongside `PeerUploads`.

1. Write the test first: as the peer, upload to `uploads/` once without
   encryption and once with SSE-KMS (`ServerSideEncryption="aws:kms"`,
   `SSEKMSKeyId="lab-key"`), printing:
   ```text
   unencrypted upload: allowed     (or: denied)
   encrypted upload: allowed       (or: denied)
   ```
2. Run it to observe the bug, then fix the bucket policy so unencrypted uploads
   are denied while SSE-KMS uploads succeed.

The checker runs both uploads itself as the peer and compares against your
printed test results.
