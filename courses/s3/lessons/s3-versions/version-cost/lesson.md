---
title: What old versions cost
summary: Measure how many bytes a versioned bucket keeps that no listing shows.
kind: code
minutes: 6
stage: judgment
sources:
- "target/botocore/data/s3/service-2.json#ListObjectVersions"
- "target/botocore/data/s3/service-2.json#ObjectVersion"
concepts: [noncurrent-cost]
assumes: [Turning versioning on]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    versioning: true
    objects:
    - generate: {count: 1000, key: "logs/2026/12/req-{i:04d}.log", size: 512, text: true}
    - generate: {count: 6, key: "images/photo-{i}.jpg", size: 200000}
    - {key: state/index.json, body: '{"tenant": "fernwood", "documents": 1532, "updated_by": "uploads", "shards": [0, 1, 2, 3, 4, 5, 6, 7]}', versions: 50}
    delete: [images/photo-0.jpg, images/photo-1.jpg, images/photo-2.jpg]
checks:
- id: logs
  type: output
  title: "`logs/`: current and noncurrent bytes match the store"
  json: {"logs/": {"current": 512000, "noncurrent": 0}}
  fail: The figures printed for `logs/` are not what the store holds.
  hint: There are more versions in this bucket than one listing page returns.
- id: images
  type: output
  title: "`images/`: current and noncurrent bytes match the store"
  json: {"images/": {"current": 600000, "noncurrent": 600000}}
  fail: The figures printed for `images/` are not what the store holds.
  hint: Three photos were deleted. Their bytes are still stored.
- id: state
  type: output
  title: "`state/`: current and noncurrent bytes match the store"
  json: {"state/": {"current": 108, "noncurrent": 5278}}
  fail: The figures printed for `state/` are not what the store holds.
  hint: One key, rewritten many times. Only one of its versions is current.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`list_objects_v2` lists current objects only. `list_object_versions` lists every version and every delete marker."
- "Each entry in `Versions` has `Size` and `IsLatest`. Entries in `DeleteMarkers` have no `Size`: they hold no data."
- "`s3.get_paginator('list_object_versions')` follows `NextKeyMarker` and `NextVersionIdMarker` for you."
---

A versioned bucket never forgets. Every overwrite keeps the previous copy,
every delete keeps all previous copies behind a delete marker, and every single
version is stored, replicated, and billed like a live object. Yet none of that
hidden storage shows up in `ListObjectsV2`, the default console view, or most
"bucket size" scripts—they only count current objects.

The classic surprise is a small file that gets rewritten frequently. A 100 KB
index file updated once a minute produces 1,440 versions a day—**144 MB/day**
of storage for a file whose visible size is still 100 KB:

```text
key                  current      noncurrent
state/index.json     1 x 108 B    49 older versions
images/photo-0.jpg   (deleted)    1 version, 200,000 B
```

## Counting every stored byte

`ListObjectVersions` returns every real version under `Versions` (each with
`Size` and `IsLatest`) and tombstones under `DeleteMarkers` (which hold no
bytes). To separate visible storage from hidden history:

- If `IsLatest` is `True`, add `Size` to **current** bytes.
- If `IsLatest` is `False`, add `Size` to **noncurrent** bytes.
- A deleted object has a delete marker on top, so *all* of its real versions
  have `IsLatest: False` and count as noncurrent.

Like `ListObjectsV2`, `ListObjectVersions` returns at most 1,000 entries per
page. Use `s3.get_paginator("list_object_versions")` so `boto3` follows
`NextKeyMarker` and `NextVersionIdMarker` across every page automatically.

Bucket-level dashboards and storage reports (such as AWS S3 Storage Lens or
gateway bucket stats) show total stored bytes across all versions, but they
cannot tell you *which prefix* is leaking space. Scanning `ListObjectVersions`
by prefix pinpoints the culprit.

## Keeping versioned storage under control

Versioning is worth its cost for human-edited documents and configuration where
accidental overwrites hurt. For frequently rewritten machine data (indexes,
caches, state files), either store it in an unversioned bucket or add a
lifecycle rule to expire noncurrent versions after a few days. Remember that
suspending versioning only stops *new* versions—it never deletes existing ones.

## The task

The `data` bucket holds logs, photos (three of which were deleted), and a state
file rewritten 50 times. Group every stored version by its **top-level prefix**
(everything up to and including the first `/`, such as `"logs/"`, `"images/"`,
`"state/"`) and print one JSON object on the last line with the current and
noncurrent byte totals for each prefix:

```json
{"logs/": {"current": 0, "noncurrent": 0}, "images/": {...}, "state/": {...}}
```

The checks compare your JSON totals byte-for-byte against the store.
