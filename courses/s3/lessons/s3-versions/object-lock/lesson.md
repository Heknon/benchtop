---
title: Object Lock and legal holds
summary: Make versions undeletable for a while with governance retention, and hold one indefinitely with a legal hold.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#PutObjectLockConfiguration"
- "target/botocore/data/s3/service-2.json#PutObjectLegalHold"
- "target/botocore/data/s3/service-2.json#BypassGovernanceRetention"
concepts: [object-lock, versioning]
assumes: [Turning versioning on]
runtime: {timeout: 30}
s3:
  buckets:
  - name: records
    object_lock: true
checks:
- id: default-retention
  type: bucket
  title: The bucket's default retention is in GOVERNANCE mode
  object_lock: {ObjectLockEnabled: Enabled, Rule: {DefaultRetention: {Mode: GOVERNANCE}}}
  hint: Object Lock is enabled on the bucket, but no default retention is set until you set one.
- id: refused
  type: requests
  title: The drill's deletes were refused by the store (5 versions)
  op: DeleteObject
  status: 403
  count: {min: 5}
  label: DeleteObject answered 403
  fail: Fewer than 5 of the drill's DeleteObject requests were refused. Did the drill run, and was every version protected?
  hint: The drill tries 4 versions without the bypass, then the contract again with it.
- id: invoices-kept
  type: versions
  title: All three invoices survived the cleanup job
  prefix: invoices/
  versions: 3
  hint: A version is protected only if it was written after the default retention was set.
- id: contract-kept
  type: versions
  title: The contract survived the administrator's governance bypass
  prefix: contracts/
  versions: 1
  hint: GOVERNANCE retention gives way to anyone allowed to bypass it. One protection does not.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`put_object_lock_configuration(Bucket=..., ObjectLockConfiguration={'ObjectLockEnabled': 'Enabled', 'Rule': {'DefaultRetention': {...}}})`."
- "`DefaultRetention` takes `Mode` and either `Days` or `Years`."
- "`put_object_legal_hold(Bucket=..., Key=..., LegalHold={'Status': 'ON'})` protects the current version of the key."
---

Versioning protects you from a delete without a version id: that only adds a
marker. It does nothing against a DELETE that names a version, which removes
the data for good. A buggy cleanup job, a compromised key or ransomware that
lists versions and deletes each one wipes a versioned bucket in minutes.

**Object Lock** makes versions undeletable (WORM: write once, read many). A
locked version cannot be deleted or overwritten in place until its
**retention** date passes; a PUT to the same key still adds a new version.
On this lab, a DELETE of a locked version answers `403 AccessDenied` with the
message `forbidden by object lock`.

Object Lock is switched on per bucket: at creation with
`ObjectLockEnabledForBucket=True`, or later on a bucket that is already
versioned (AWS and this lab both accept that). It needs versioning and keeps it
on for good: this lab refuses to suspend versioning on a locked bucket with
`InvalidBucketState`. Each version can then carry two independent protections:

| Protection | Ends | Who can remove it early |
|---|---|---|
| retention, `GOVERNANCE` mode | on its retain-until date | anyone with the bypass permission, sending `x-amz-bypass-governance-retention: true` |
| retention, `COMPLIANCE` mode | on its retain-until date | nobody, not even the account root |
| legal hold | when it is turned off | anyone allowed to `PutObjectLegalHold` |

A bucket's **default retention** applies a mode and a period to every version
written after it is set:

```json
{"ObjectLockEnabled": "Enabled",
 "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 1}}}
```

Versions written before that carry no retention. A **legal hold** is set per
object version and has no date: it is for "keep this until the lawyers say
otherwise". It protects even where governance retention can be bypassed.

### Governance first

Start with GOVERNANCE. Compliance mode is for regulations that demand it, and
it is final: a version locked for seven years by mistake stays, and is billed,
for seven years. Nobody can shorten it, and on AWS the only way out is closing
the account. Use governance while you test, give the bypass permission to very
few principals, and switch to compliance only when the period is right.

### The drill

The lesson ships `drill.py`, which your program runs at the end. It plays a
bad night: a cleanup job deletes every version in the bucket, then an
administrator with the governance bypass deletes the contract. Watch which of
its deletes the store refuses.

### The task

The `records` bucket was created with Object Lock enabled. Before the program
writes three invoices and a contract, give the bucket a default retention of
one day in GOVERNANCE mode. After writing, put a legal hold on
`contracts/fernwood.pdf`. Every version must survive the drill.

Retention here is one real day, not a lab day; the lab removes the run's
buckets with an administrative purge, which locks do not stop.
