---
title: When keys leak
summary: An access key ends up somewhere it should not. What to do first, what the errors mean, and how to design so the next leak matters less.
kind: quiz
minutes: 5
stage: failure
sources:
- "target/botocore/data/sts/service-2.json#AssumeRole"
- "target/botocore/data/iam/service-2.json#UpdateAccessKey"
- "target/botocore/data/s3/service-2.json#PutObjectAcl"
concepts: [credentials, temporary-credentials, acls-legacy]
assumes: [Your first bucket policy]
quiz:
  questions:
  - id: first-step
    prompt: |
      A developer pushed a config file with the reporting service's access key
      and secret to a public repository. They noticed an hour later and
      force-pushed a commit that removes the file. What should happen first?
    options:
    - {id: history, label: "Rewrite the repository history so that no commit anywhere contains the key"}
    - {id: revoke, label: "Deactivate the key now, give the service a new one, then review the old key's use"}
    - {id: secret, label: "Keep the access key ID, and generate a new secret key to go with it"}
    - {id: watch, label: "Watch the store's usage for that key, and act only if anything unusual shows up"}
    answer: revoke
    explanation: "Scanners copy keys from public repositories within minutes, so the key must be assumed taken; removing it from git hides it from no one who already has it. An access key and its secret are a pair: you do not get a new secret for the same key ID, you create a new key and delete the old one. Deactivating first (`UpdateAccessKey` to `Inactive`) lets you switch it back on if something critical breaks while you roll out the new one."
  - id: invalid-key
    prompt: |
      After the old key was deleted, one worker's logs fill with:

      ```text
      botocore.exceptions.ClientError: An error occurred (InvalidAccessKeyId)
      when calling the PutObject operation
      ```

      What does the store mean?
    options:
    - {id: unknown, label: "It does not know the access key ID: the worker still signs with the deleted key"}
    - {id: signature, label: "It knows the key, but the signature was made with a different secret"}
    - {id: policy, label: "It knows the key and the signature, but no policy allows the PutObject"}
    - {id: clock, label: "The worker's clock is too far off for the signature to be accepted"}
    answer: unknown
    explanation: "Each failure has its own code. In the lab, a deleted key answered `InvalidAccessKeyId`, a right key with a wrong secret `SignatureDoesNotMatch`, and a valid user without permission `AccessDenied`; clock skew gives `RequestTimeTooSkewed`. A worker on `InvalidAccessKeyId` after a rotation is one that never got the new key: find where it reads its credentials (environment, config file, a baked image)."
  - id: presigned
    prompt: |
      The leaked key had also been used to sign presigned download links with a
      7-day expiry, and some of them were posted in a public chat. You
      deactivated the key. What happens to those links?
    options:
    - {id: until-expiry, label: "They keep working until each one's expiry: the signature was valid when made"}
    - {id: stop, label: "They stop working: the store checks the signing key on every request"}
    - {id: policy-only, label: "They keep working unless the bucket policy is changed to deny them"}
    - {id: half, label: "Only links signed in the last hour stop; older ones were already cached"}
    answer: stop
    explanation: "A presigned URL is a request signed in advance; the store verifies it, and the signer's permissions, when it is used. In the lab, a link answered `200`, then `403` while its key was inactive, `200` again once the key was reactivated, and `403` after the signer lost its policy or the key was deleted. Revoking the key is how you revoke its links, which is one more reason to sign links with a key used for nothing else."
  - id: temporary
    prompt: |
      To stop long-lived keys sitting in CI, a pipeline now calls STS
      `AssumeRole` at the start of each job and exports the `AccessKeyId` and
      `SecretAccessKey` it returns. Every S3 request in the job is refused.
      What is missing?
    options:
    - {id: region, label: "The region: temporary credentials only work in the region that issued them"}
    - {id: token, label: "The session token: temporary credentials are three values, not two"}
    - {id: policy, label: "A bucket policy naming the CI job: roles cannot use identity policies"}
    - {id: wait, label: "Time: temporary credentials take a few minutes to become active"}
    answer: token
    explanation: "`AssumeRole` returns `AccessKeyId`, `SecretAccessKey`, `SessionToken` and `Expiration`. Every request must carry the token (`AWS_SESSION_TOKEN`, or `aws_session_token=` in boto3), or the store does not recognise the key. The point of the exercise is `Expiration`: a copied set of temporary credentials stops working on its own, typically within an hour. Ceph RGW serves STS when it is configured with an STS key and roles; this lab does not set it up, so it is shown here rather than run."
  - id: acl
    prompt: |
      After the incident, a review finds the old exports were uploaded with
      `ACL="public-read"`. Someone has already removed the bucket policy
      statement with `Principal: "*"`. Can an anonymous request still read
      those exports?
    options:
    - {id: acl-yes, label: "Yes: each object's ACL grants READ to all users, whatever the policy says"}
    - {id: acl-no, label: "No: the bucket policy decides, and ACLs only apply when no policy exists"}
    - {id: owner, label: "No: only the uploader's own credentials can use an object ACL"}
    - {id: listing, label: "Only if they can also list the bucket to find the keys"}
    answer: acl-yes
    explanation: "ACLs are a separate, older grant mechanism stored on each object. In the lab, an object uploaded with `public-read` was readable anonymously with no bucket policy at all, until its ACL was set back to `private` (or the bucket's `IgnorePublicAcls` was switched on). Knowing a key is enough to read it; listing is not needed."
  - id: blast-radius
    prompt: |
      The leaked key was shared by five services: uploads, thumbnails,
      reports, billing and the admin tool. Which change most reduces the
      damage the next leaked key can do?
    options:
    - {id: rotate, label: "Rotate the shared key automatically every 30 days, in all five services at once"}
    - {id: per-service, label: "One user and key per service, each allowed only that service's actions and prefixes"}
    - {id: encrypt, label: "Encrypt the key in each service's configuration file with a master password"}
    - {id: vault, label: "Move the shared key from config files into a secrets manager that audits reads"}
    answer: per-service
    explanation: "A leaked key does what its user is allowed to do. Five services on one key means a leak in the least careful one exposes everything the admin tool can do, and revoking it stops all five at once. Separate users with least-privilege policies limit what one leak exposes and let you revoke one service's key without stopping the rest. Rotation and secrets managers are good too, but they shorten or hide the exposure; they do not shrink it."
---

Access keys leak: committed to repositories, printed in CI logs, copied into
tickets, left on laptops. What happens next depends on three things: how fast
the key is revoked, what the key was allowed to do, and what else was signed
with it.

**Revoking.** An access key is a pair, the key ID and its secret. You cannot
change the secret of a key; you create a new key, move the service to it, and
deactivate and then delete the old one. Each refusal from the store has its
own error code, and reading it tells you which of those steps a failing
client missed.

**What the key could do.** A key acts with its user's permissions: every
identity policy attached to the user, plus every bucket policy that names it.
That is the **blast radius** of a leak. Grants that do not name the key at
all, such as a bucket policy for `*` or an object ACL for all users, are
exposed with or without a leak.

**What was signed with it.** Presigned URLs and POST forms carry a signature
made with the key's secret.

**Temporary credentials** shrink the window. Instead of a key that lives until
someone deletes it, a client asks a token service (STS, `AssumeRole`) for
credentials that expire on their own, typically after an hour. The response
carries more than a key and a secret; the questions ask what.
