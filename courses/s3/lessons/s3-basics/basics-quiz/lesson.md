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
    explanation: "Keys are plain strings, not directories. `HEAD` on `invoices/2026/` returns 404 unless someone explicitly wrote a zero-byte marker object under that exact key (as web consoles do when you click 'Create folder'). To check whether any objects live under a prefix, call `ListObjectsV2` with that prefix and `MaxKeys=1`."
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
    explanation: "`KeyCount` counts the entries returned in the response, and with a delimiter each common prefix counts as one entry no matter how many keys sit underneath it. Ten tenants holding 300 objects each still answer `KeyCount: 10` here. To count actual objects, list without a delimiter and count `Contents` across every page."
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
      What does the store answer?
    options:
    - {id: denied, label: "403 AccessDenied"}
    - {id: nokey, label: "404 NoSuchKey"}
    - {id: empty, label: "200 with an empty body"}
    - {id: nobucket, label: "404 NoSuchBucket"}
    answer: denied
    hint: Saying "no such key" tells the caller something about what the bucket holds. Which permission protects that?
    explanation: "Without `s3:ListBucket`, S3 refuses to reveal whether a key exists and answers `403 AccessDenied` even when the key is missing (both AWS S3 and Ceph RGW behave this way). Code that waits for a `404` to detect 'not uploaded yet' will never see one unless the caller is also granted `s3:ListBucket`."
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
    explanation: "All eight PUTs succeed and the object holds whichever writer finished last, intact. Each PUT replaces the whole object atomically so readers never see mixed bytes, but the store takes no locks, so seven updates are silently lost. To refuse a second writer, attach a conditional header such as `If-None-Match: *` for create-only writes."
---

Before moving on to large transfers and access control, test your mental model
against five situations pulled straight from real application bugs.

Approach every question the way an object store actually sees it: a flat map
from string keys to whole objects, listed in pages, answering each HTTP request
on its own.
