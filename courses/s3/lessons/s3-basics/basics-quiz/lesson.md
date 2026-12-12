---
title: Reading the object model
summary: Five situations from real code, answered from what this lab's store actually did.
kind: quiz
minutes: 5
stage: judgment
concepts: [object-model, prefixes-delimiters, error-codes, consistency]
assumes: [Keys, prefixes and the folder illusion]
sources:
- "target/botocore/data/s3/service-2.json#ListObjectsV2"
- "target/botocore/data/s3/service-2.json#HeadObject"
- "target/botocore/data/s3/service-2.json#PutObject"
- "docs/evidence/listing.out"
- "docs/evidence/semantics.out"
quiz:
  questions:
  - id: folder-head
    prompt: |
      A listing with `Prefix='invoices/2026/'` returns 340 objects, such as
      `invoices/2026/03/INV-1042.pdf`. Nobody ever wrote an object under the key
      `invoices/2026/` itself. What does `head_object(Bucket=b, Key='invoices/2026/')` answer?
    options:
    - {id: notfound, label: "404, because no object has exactly that key"}
    - {id: empty, label: "200 with `Content-Length: 0`, as for any folder"}
    - {id: total, label: "200 with the total size of the 340 objects"}
    - {id: denied, label: "403, because folders can be listed but not read"}
    answer: notfound
    hint: Think of a bucket as a map from strings to objects. Which strings are keys in it?
    explanation: "Measured in this lab: a HEAD on a \"folder\" with no marker object answered 404, with objects below it. Keys are plain strings; `invoices/2026/` exists only if something wrote that exact key, as consoles do when you click \"create folder\". To ask whether a folder has anything in it, list with that prefix and `MaxKeys=1`."
  - id: keycount
    prompt: |
      `list_objects_v2(Bucket=b, Prefix='tenants/', Delimiter='/')` answers with
      `KeyCount: 10`, `IsTruncated: false`, ten `CommonPrefixes` and no `Contents`.
      What does that tell you about the objects under `tenants/`?
    options:
    - {id: prefixes, label: "Their keys fall into 10 groups below `tenants/`; their number is unknown"}
    - {id: objects, label: "There are exactly 10 objects under `tenants/`, at any depth"}
    - {id: direct, label: "There are 10 objects directly under `tenants/` and none deeper"}
    - {id: markers, label: "There are 10 zero-byte folder markers and no other objects"}
    answer: prefixes
    hint: What does a delimiter do to every key that has another `/` after the prefix?
    explanation: "`KeyCount` counts the entries in the response, and with a delimiter each common prefix is one entry however many keys it stands for. In the lab's evidence run this exact listing answered `KeyCount: 10` over 10 tenants holding 300 objects each, 3,001 keys in all (one of them a folder marker). To count objects, list without a delimiter and count `Contents` on every page."
  - id: prefix-match
    multiple: true
    prompt: |
      A cleanup job deletes everything returned by `list_objects_v2(Bucket=b, Prefix='logs/2026')`.
      Which of these keys does it delete? Select all that apply.
    options:
    - {id: a, label: "`logs/2026/01/app.log`"}
    - {id: b, label: "`logs/2026-archive/app.log`"}
    - {id: c, label: "`logs/2026.tar.gz`"}
    - {id: d, label: "`archive/logs/2026/app.log`"}
    answer: [a, b, c]
    hint: Compare each key with the prefix one character at a time, from the start.
    explanation: "A prefix is a string comparison from the first character: every key that starts with `logs/2026` matches, whatever follows. It never matches in the middle of a key, so `archive/logs/2026/app.log` is safe. End a folder-like prefix with the delimiter, `logs/2026/`, to get only what is inside it."
  - id: forbidden
    prompt: |
      A thumbnail service's only permission is `s3:GetObject` on `uploads/*`.
      It asks for `uploads/7f3a.png`, which has not been uploaded yet.
      What does it get from the store in this lab?
    options:
    - {id: denied, label: "403 AccessDenied"}
    - {id: nokey, label: "404 NoSuchKey"}
    - {id: empty, label: "200 with an empty body"}
    - {id: nobucket, label: "404 NoSuchBucket"}
    answer: denied
    hint: Saying "no such key" tells the caller something about what the bucket holds. Which permission protects that?
    explanation: "Measured in this lab: a user with only `s3:GetObject` got 403 AccessDenied for a missing key, and 404 NoSuchKey once it also had `s3:ListBucket`. AWS behaves the same way. So a 403 from a GET does not prove that the object exists, and code that waits for a 404 to decide \"not uploaded yet\" never sees one. Grant `s3:ListBucket` when callers need to tell the two apart."
  - id: writers
    prompt: |
      Eight workers each PUT a different JSON body to `state/index.json` at the same
      moment, with no conditional headers. What happens?
    options:
    - {id: lastwins, label: "All eight succeed; the object holds one writer's complete body"}
    - {id: conflict, label: "One succeeds; the other seven get 409 Conflict"}
    - {id: precondition, label: "One succeeds; the other seven get 412 Precondition Failed"}
    - {id: mixed, label: "All eight succeed; the object may mix bytes of several bodies"}
    answer: lastwins
    hint: Does a plain PUT carry anything the store could use to refuse it?
    explanation: "Measured in this lab: all eight PUTs succeeded and the object held one complete body (`{\"writer\": 6}`). Each PUT replaces the whole object atomically, so readers never see a mix, and the store takes no locks, so seven updates are lost without an error. To refuse a second writer, make the write conditional: `If-None-Match: *` for create-only, which this store supports."
---

Five short situations, each taken from code that people write against object
stores. Every answer was observed on this lab's Ceph RGW 19.2.3 in the course's
evidence runs (`docs/evidence/listing.out` and `docs/evidence/semantics.out`),
and where AWS behaves differently the explanation says so.

Read each one as the store sees it: a flat map from keys to whole objects,
listed in pages, answering each request on its own.
