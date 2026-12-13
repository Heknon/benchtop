---
title: Turning versioning on
summary: Keep every write of a key, and read an old one back by its version id.
kind: code
minutes: 6
stage: happy
sources:
- "target/botocore/data/s3/service-2.json#PutBucketVersioning"
- "target/botocore/data/s3/service-2.json#ListObjectVersions"
concepts: [versioning]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
checks:
- id: enabled
  type: bucket
  title: Versioning on the bucket is `Enabled`
  versioning: Enabled
  hint: A new bucket has never had versioning; it stays off until you switch it on.
- id: three
  type: versions
  title: "`settings.json` has three stored versions"
  key: settings.json
  versions: 3
  noncurrent: 2
  delete_markers: 0
  hint: Versioning only keeps writes made after it was switched on. Writes before that replace each other.
- id: first
  type: output
  title: The program printed the first body written, read back from the store
  regex: '^first:.*"theme":\s*"light"'
  fail: No `first:` line shows the body of the first write.
  hint: Versions of a key are listed newest first.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`s3.put_bucket_versioning(Bucket=..., VersioningConfiguration={'Status': 'Enabled'})`."
- "`list_object_versions(Bucket=..., Prefix='settings.json')['Versions']` gives each version's `VersionId`, `IsLatest` and `LastModified`."
- "`get_object` takes a `VersionId=` argument; without it you get the current version."
---

Overwrite `settings.json` by mistake in a plain bucket and the old bytes are
gone forever: every `PUT` to an existing key replaces the object with no undo.
**Versioning** turns each key into a stack of immutable revisions. Every `PUT`
adds a new **version** with its own **version id**, while previous versions
stay stored and readable by id:

```text
PUT settings.json  light       ->  v1 (current)
PUT settings.json  dark        ->  v2 (current), v1 noncurrent
PUT settings.json  solarized   ->  v3 (current), v1 v2 noncurrent
GET settings.json              ->  solarized
GET settings.json?versionId=v1 ->  light
```

A plain `GET` always returns the **current** version, so existing applications
that know nothing about versioning keep working unchanged. Older revisions
become **noncurrent**: they appear in `ListObjectVersions`, can be fetched with
`VersionId=...`, and are stored and billed just like live objects.

## Three versioning states, not two

A bucket's versioning is always in one of three states:

| State | What a `PUT` does | How you get there |
|---|---|---|
| never enabled | replaces the single object (its version id is the literal string `"null"`) | every new bucket starts here |
| `Enabled` | adds a new version with a unique version id | `PutBucketVersioning` with `Status: "Enabled"` |
| `Suspended` | writes with version id `"null"`, replacing any previous `"null"` version while keeping older versioned revisions | `Status: "Suspended"` |

Objects written while versioning is off or suspended share the special version
id `"null"`, so there can be at most one `"null"` version per key. Once
versioning is enabled on a bucket, it can **never** return to "never
enabled"—you can only suspend it, and every version already stored stays until
explicitly deleted or expired.

Version ids are opaque strings chosen by the store (31 characters on this lab,
such as `c3MZ2L4CGxbzZtXwwrAibez.oPHZm02`). Never parse them or sort by them;
use `IsLatest` and `LastModified` from `ListObjectVersions` to determine order.

## The task

The starter writes three themes to `settings.json` and prints the current
value. Enable versioning on the bucket *before* the writes, then read back the
**first** version written using its `VersionId` and print it on a line starting
with `first:`.

### What to look for

After your run, inspect the bucket view: `settings.json` should show three
versions—the latest write as current and the two earlier writes as noncurrent.
