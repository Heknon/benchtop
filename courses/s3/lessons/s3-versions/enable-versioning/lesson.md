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
gone: a PUT to an existing key replaces the object, and there is no undo.
**Versioning** changes that. With it on, every PUT to a key adds a new
**version** with its own **version id**, and the previous ones stay stored,
readable by id.

```text
PUT settings.json  light       ->  v1 (current)
PUT settings.json  dark        ->  v2 (current), v1 noncurrent
PUT settings.json  solarized   ->  v3 (current), v1 v2 noncurrent
GET settings.json              ->  solarized
GET settings.json?versionId=v1 ->  light
```

A plain GET still returns the **current** version, so code that does not know
about versions keeps working. The older ones are **noncurrent**: listed by
`ListObjectVersions`, readable with `VersionId=`, and stored (and paid for)
like any other object.

### Three states, not two

A bucket's versioning is in one of three states:

| State | What a PUT does | How you get there |
|---|---|---|
| never enabled | replaces the object (its version id is `null`) | every new bucket starts here |
| `Enabled` | adds a version | `PutBucketVersioning` with `Status: Enabled` |
| `Suspended` | replaces the `null` version; older versions stay | `Status: Suspended` |

Once enabled, a bucket can never go back to "never enabled": the best you can
do is suspend it, and every version already kept stays until something deletes
it. That matters for cost (the next lessons) and is required by replication and
Object Lock.

Version ids are opaque strings chosen by the store: on this lab they are 31
characters like `c3MZ2L4CGxbzZtXwwrAibez.oPHZm02`. Don't parse them or compare
them for order; use `IsLatest` and `LastModified` from the listing.

### The task

The starter writes three themes to `settings.json` and prints what it reads.
Turn versioning on before the writes, then read back the **first** body written
by its version id and print it on a line starting with `first:`.

After your run, the bucket view shows the three versions of the key. The
current one is the last write; the other two are noncurrent.
