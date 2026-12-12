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

Versioning protects against a plain `DELETE` without a version id, because that
only pushes a delete marker. It does **not** stop a `DELETE` that names a
`VersionId`—which permanently erases those bytes. A buggy cleanup script, a
stolen admin key, or ransomware that lists versions and deletes each one by id
can wipe a versioned bucket in minutes.

## Write-once, read-many with Object Lock

**Object Lock** enforces WORM (write once, read many) immutability on object
versions. A locked version cannot be deleted or modified until its protection
ends; calling `PUT` on the same key simply creates a new version alongside it.
Deleting a locked version fails with `403 AccessDenied` (`forbidden by object
lock`).

Object Lock requires versioning and prevents anyone from suspending it
(`InvalidBucketState`). Once enabled on a bucket, each version can carry two
independent locks:

| Protection | When it ends | Who can override it early |
|---|---|---|
| Retention (`GOVERNANCE` mode) | on its retain-until date | principals with bypass permission sending `x-amz-bypass-governance-retention: true` |
| Retention (`COMPLIANCE` mode) | on its retain-until date | **nobody**—not even the account root |
| Legal hold (`ON` / `OFF`) | when explicitly turned `OFF` | principals with `s3:PutObjectLegalHold` (governance bypass does **not** lift it) |

Retention can be set either per object version or automatically via a bucket's
**default retention**, which applies to every new version written *after* the
default is configured (existing versions are unaffected):

```json
{
  "ObjectLockEnabled": "Enabled",
  "Rule": {"DefaultRetention": {"Mode": "GOVERNANCE", "Days": 30}}
}
```

A **legal hold** has no expiration date—it is an indefinite freeze ("keep this
until legal clears it") that holds even against an administrator using
governance bypass.

> [!WARNING]
> **Start with `GOVERNANCE`.** `COMPLIANCE` mode is irreversible: locking
> objects for seven years by mistake means paying to store them for seven years
> with no way to shorten the lock. Test in `GOVERNANCE` mode first, restrict
> the bypass permission tightly, and switch to `COMPLIANCE` only when your
> retention period is verified.

## The drill

This lesson includes `drill.py`, which your program invokes at the end. It
simulates a worst-case night: a runaway cleanup script attempts to delete every
version in the bucket by id, and then an administrator with governance bypass
attempts to delete the contract.

## The task

The `records` bucket already has Object Lock enabled. Before the starter writes
three invoices and a contract:

1. Configure a bucket default retention of **1 day** in **`GOVERNANCE`** mode.
2. After the objects are written, place a **legal hold** on
   `contracts/fernwood.pdf`.

Every version must survive the drill. (Retention here uses 1 real day rather
than a lab day; the lab tears down run buckets afterwards with an admin purge.)
