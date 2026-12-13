---
title: What protects you from a bad delete
summary: "Versioning, replication, governance and compliance retention, legal holds: which one stops which mistake."
kind: quiz
minutes: 5
stage: failure
concepts: [replication, object-lock, versioning]
assumes: [Turning versioning on]
sources:
- "target/botocore/data/s3/service-2.json#PutBucketReplication"
- "target/botocore/data/s3/service-2.json#ObjectLockRetentionMode"
- "target/botocore/data/s3/service-2.json#BypassGovernanceRetention"
- "target/botocore/data/s3/service-2.json#PutObjectLegalHold"
hints:
- For each scenario, ask who is doing the damage and which permissions they hold.
- A copy of the data protects you only if the mistake does not reach the copy too.
quiz:
  questions:
  - id: markers
    prompt: |
      A script runs `delete_objects` on 40,000 keys under `docs/` of a
      versioned bucket. It sends keys only, no version ids. An hour later,
      what can you get back?
    options:
    - {id: all, label: "Everything: remove the delete markers and the old versions are current again"}
    - {id: none, label: "Nothing: a batch delete removes every version of each key it names"}
    - {id: replica, label: "Only what a replica holds; versioning does not cover batch deletes"}
    - {id: recent, label: "Only objects written in the last 24 hours, which the store keeps in a trash"}
    answer: all
    explanation: "Without version ids, each delete adds a delete marker and removes no data. Deleting the markers restores every object with its original version id, as in the undelete lesson. A delete that names version ids is a different matter: that data is gone unless something else protects it."
  - id: replication
    prompt: |
      A bucket is replicated to a second site. An application bug overwrites
      10,000 objects with empty bodies. What does the replica hold a few
      minutes later?
    options:
    - {id: good, label: "The good data: replication copies new keys, not overwrites"}
    - {id: empty, label: "The empty bodies as current versions, like the source"}
    - {id: paused, label: "The good data: replication pauses when many writes look like an error"}
    - {id: stale, label: "The good data until someone triggers a manual resync"}
    answer: empty
    explanation: "Replication copies each new version, faithfully and quickly, mistakes included. Because replication needs versioning on both sides, the previous versions are still there as noncurrent versions, and that is what saves you, not the second copy. Replication protects against losing a site, not against a bad write."
  - id: stolen-keys
    prompt: |
      An attacker holds the bucket owner's access keys and deletes every
      version they can find, by version id. Which protection, set up
      beforehand, keeps the data?
    options:
    - {id: versioning, label: "Versioning, enabled on the bucket"}
    - {id: replica, label: "Replication to a second bucket in the same account"}
    - {id: governance, label: "Object Lock retention in GOVERNANCE mode"}
    - {id: compliance, label: "Object Lock retention in COMPLIANCE mode"}
    answer: compliance
    explanation: "Deletes by version id remove versions, in the source and, with the same keys, in any bucket of the same account. Governance retention gives way to principals allowed to bypass it, and the owner normally is. Compliance retention cannot be removed or shortened by anyone until it expires, which is also why it is dangerous to set by mistake."
  - id: hold
    prompt: |
      A version has GOVERNANCE retention and a legal hold. An administrator
      deletes it by version id with `BypassGovernanceRetention=True`. What
      does this lab's gateway answer?
    options:
    - {id: deleted, label: "204: the bypass overrides every lock on the version"}
    - {id: marker, label: "204, but it only adds a delete marker; the version stays"}
    - {id: refused, label: "403 AccessDenied, `forbidden by object lock`"}
    - {id: hold-off, label: "200, and the legal hold is switched off first"}
    answer: refused
    explanation: "Measured in the Object Lock drill: the bypass lifts governance retention only. A legal hold has no bypass; it must be switched off with PutObjectLegalHold first, by someone allowed to. That is why holds are for cases where the data must stay whatever an administrator decides."
  - id: compliance-mistake
    prompt: |
      A default retention of 10 years in COMPLIANCE mode was set on a bucket
      by mistake, and a million objects were written since. What can the
      bucket owner do about those objects?
    options:
    - {id: shorten, label: "Shorten their retention with PutObjectRetention"}
    - {id: bypass, label: "Delete them with the governance bypass header"}
    - {id: config, label: "Remove the default retention; existing objects are released"}
    - {id: wait, label: "Nothing until each retention expires; only new writes can change"}
    answer: wait
    explanation: "Compliance retention can be extended but never shortened or bypassed, by anyone, including the account root. Changing the bucket's default affects new versions only. On AWS the only way out is closing the account. Test with GOVERNANCE first, and switch to compliance only when the period is right."
---

Accidental scripts, application bugs, and stolen credentials defeat completely
different defences. A tool that saves you from one can do nothing against
another:

- **Versioning** keeps previous versions when a key is overwritten or deleted
  without a version id.
- **Replication** asynchronously copies every new version written to a bucket
  over to a second bucket (often in another region or site) to survive losing
  the primary site—it requires versioning on both buckets and copies bad writes
  just as faithfully as good ones.
- **Object Lock** (`GOVERNANCE` or `COMPLIANCE` retention, plus **legal
  holds**) prevents even version-id deletes while the lock is active.

Work through these five failure scenarios and decide what survives and which
control would have stopped the damage.
