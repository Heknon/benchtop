---
title: When a Deny wins
summary: A broad Deny written to stop deletes also blocks the reads another statement allows; narrow it without losing the protection.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#GetBucketPolicy"
- "target/botocore/data/s3/service-2.json#PutBucketPolicy"
concepts: [policy-evaluation]
assumes: [Your first bucket policy]
runtime: {timeout: 30}
s3:
  identities: [peer]
  buckets:
  - name: data
    objects:
    - {key: shared/handbook.md, body: "# Team handbook\n"}
    - {key: shared/holidays-2027.csv, body: "date,name\n2027-01-01,New Year\n"}
    - {key: private/board-minutes.txt, body: "minutes..."}
    - {key: scratch/tmp-0412.bin, size: 1024}
    policy:
      Version: "2012-10-17"
      Statement:
      - Sid: TeamWorksInShared
        Effect: Allow
        Principal: {AWS: ["{peer}"]}
        Action: ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"]
        Resource: ["arn:aws:s3:::{bucket}/shared/*"]
      - Sid: NoDeletesExceptOwner
        Effect: Deny
        NotPrincipal: {AWS: ["{owner}"]}
        Action: ["s3:*"]
        Resource: ["arn:aws:s3:::{bucket}/*"]
checks:
- id: peer-reads-shared
  type: access
  title: The peer can read and add files in `shared/`
  attempts:
  - {as: peer, op: get, key: shared/handbook.md, expect: allow}
  - {as: peer, op: put, key: shared/rota-2027.csv, expect: allow}
  hint: Every statement that matches a request is considered. Which statement matches the peer's GetObject, and with what effect?
- id: deletes-blocked
  type: access
  title: The peer still cannot delete anything
  attempts:
  - {as: peer, op: delete, key: shared/holidays-2027.csv, expect: deny, fail: "The peer could delete `shared/holidays-2027.csv`. The first statement allows deletes; something still has to refuse them."}
  hint: Removing the Deny removes the protection too. The first statement still allows `s3:DeleteObject`.
- id: owner-deletes
  type: access
  title: The owner can still delete
  attempts:
  - {as: owner, op: delete, key: scratch/tmp-0412.bin, expect: allow, fail: "The owner could not delete `scratch/tmp-0412.bin`: the Deny now applies to the owner as well."}
- id: peer-not-private
  type: access
  title: The peer cannot read `private/`
  attempts:
  - {as: peer, op: get, key: private/board-minutes.txt, expect: deny}
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`json.loads(s3.get_bucket_policy(Bucket=bucket)['Policy'])` gives you the statements as a dict to edit."
- "A `Deny` is not cancelled by any `Allow`. To let a request through, the Deny must not match it."
- "Which actions did the author of `NoDeletesExceptOwner` mean to refuse? `s3:*` is every action."
---

The team's shared folder was working until someone added a statement "so
nobody but the owner can delete anything". Since then the peer gets
`AccessDenied` on every read, though the policy plainly allows it:

```text
TeamWorksInShared     Allow  peer           GetObject, PutObject, DeleteObject  shared/*
NoDeletesExceptOwner  Deny   all but owner  s3:*                                 <bucket>/*
```

A request is decided by **every** statement that matches it, from every policy
that applies (the bucket policy and the caller's identity policies), and the
order of statements does not matter:

```text
            any matching Deny? ── yes ──▶ denied
                  │ no
            any matching Allow? ─ yes ──▶ allowed
                  │ no
                  ▼
               denied (implicit)
```

An explicit **Deny** wins over any number of Allows. That is what makes it
useful: a Deny is a guardrail that a later, careless Allow cannot undo. It is
also why a Deny that matches too much breaks things that look granted: the
peer's `GetObject` on `shared/handbook.md` matches the Allow, and also matches
`s3:*` on `<bucket>/*` in the Deny.

**`NotPrincipal`** means "everyone except these". It exists for exactly this
kind of guardrail, and it is easy to get wrong: on AWS, a role session or a
federated user does not match the role's ARN, so `NotPrincipal` statements
often deny more than intended. A `Deny` with `Principal: "*"` and a condition
on `aws:PrincipalArn` is the usual alternative. Ceph RGW 19.2 evaluates both.

On this store the owner is not exempt from its own bucket policy: a Deny with
`Principal: "*"` refuses the owner's requests too. In the lab, a Deny of `s3:*`
on both the bucket and `<bucket>/*` locked the owner out completely: reads,
listings, and even `DeleteBucketPolicy` answered `AccessDenied`, and only a
store administrator could remove it. AWS lets the account's root user delete
such a policy; on other stores, test a broad Deny on a scratch bucket first.

## Common traps

- **Deleting the Deny.** The reads work again, and so do the peer's deletes:
  the first statement allows `s3:DeleteObject`.
- **`Principal: "*"` instead of `NotPrincipal`.** The guardrail now refuses the
  owner's deletes too.
- **Adding another Allow.** No Allow can override a matching Deny.

## The task

The broken policy is already attached to the bucket. Fetch it with
`get_bucket_policy`, narrow the `NoDeletesExceptOwner` Deny statement so the
peer can read and upload in `shared/` again, and save the updated policy back.
Deletes must remain blocked for everyone except the owner. Keep your edit
minimal—just as you would when patching a production policy written by another
team.

The checker tests reads, writes, and deletes as the peer, and verifies that the
owner can still delete a scratch file.
