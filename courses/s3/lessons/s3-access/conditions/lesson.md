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

Security asked for a rule: nothing lands in `uploads/` unless it is encrypted
with the platform's KMS key. Someone found the standard policy for this,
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

Nobody tried an unencrypted upload. On this store, it is accepted.

### Conditions

A **condition** makes a statement match only when the request's context
satisfies it. The context is a set of **condition keys**: some describe the
caller (`aws:SourceIp`, `aws:SecureTransport`), some the request
(`s3:prefix`, `s3:x-amz-server-side-encryption`, which holds the value of the
`x-amz-server-side-encryption` header, `aws:kms` or `AES256`).

```text
"Condition": { "<operator>": { "<key>": "<value or list>" } }
```

| Operator | Matches when |
|---|---|
| `StringEquals` / `StringNotEquals` | the key's value is / is not one of the values |
| `StringLike` | the value matches a pattern with `*` and `?` |
| `Bool` | the value is `"true"` / `"false"` |
| `IpAddress` / `NotIpAddress` | the source address is / is not in a CIDR range |
| `Null` | `"true"`: the key is absent from the request; `"false"`: it is present |

The hard case is a key the request does not carry. An upload without
encryption sends no `x-amz-server-side-encryption` header, so the key has no
value. Whether `StringNotEquals` against a missing value counts as a match is
exactly where stores differ. AWS documents that a negated operator matches
when the key is absent, so the policy above works there. Ceph RGW 19.2 does
not match it, as the lab's evidence run shows, so the Deny never applies to
the requests it was written for. The `Null` operator says what you mean on any
store.

The same lab found another Deny that quietly does nothing here: a Deny on
`aws:SecureTransport: "false"` still let plain-HTTP requests through. A policy
copied from AWS documentation is a hypothesis about your store until a test
says otherwise.

### Testing a policy

A policy is code, and the only proof it works is a request that should fail
and does. Test both sides: the request the Deny must refuse, and the request
it must still allow. A Deny that refuses everything passes the first test.

## Common traps

- **Trusting the policy text.** The store accepts a policy it will never apply
  the way you read it.
- **Testing as the owner only.** The owner's requests go through the same
  bucket policy here, but your test should use the identity that really
  uploads: the peer.
- **Fixing it so tightly that encrypted uploads fail too.** Check both sides.

### The task

The starter attaches the policy above, plus the peer's `PeerUploads` Allow.
Write the test first: as the peer, upload to `uploads/` once without
encryption and once with SSE-KMS (`ServerSideEncryption="aws:kms"`,
`SSEKMSKeyId="lab-key"`), and print one line for each:

```text
unencrypted upload: allowed     (or: denied)
encrypted upload: allowed       (or: denied)
```

Run it and see the problem. Then fix the Deny so the unencrypted upload is
refused and the encrypted one is not. The checker makes both uploads itself as
the peer, and compares with what your test printed.
