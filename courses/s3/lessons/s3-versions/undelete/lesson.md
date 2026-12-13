---
title: Undeleting with delete markers
summary: Restore a deleted prefix in a versioned bucket by removing its delete markers, without writing a byte.
kind: code
minutes: 7
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#DeleteMarker"
- "target/botocore/data/s3/service-2.json#DeleteMarkerEntry"
- "target/botocore/data/s3/service-2.json#ListObjectVersions"
concepts: [delete-markers, versioning]
assumes: [Turning versioning on]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    versioning: true
    objects:
    - {key: docs/handbook.md, body: "# Handbook", versions: 2}
    - {key: docs/onboarding.md, body: "# Onboarding"}
    - {key: docs/pricing.csv, body: "plan,eur\nbasic,9\n"}
    - {key: docs/roadmap.md, body: "# Roadmap", versions: 3}
    - {key: docs/logo.svg, body: "<svg/>"}
    - {key: tmp/build.log, body: "build ok"}
    delete: [docs/handbook.md, docs/onboarding.md, docs/pricing.csv, docs/roadmap.md, docs/pricing.csv, tmp/build.log]
checks:
- id: restored
  type: versions
  title: Every object under `docs/` is current again, with its original version id
  prefix: docs/
  current: object
  original_ids: true
  hint: Removing a delete marker brings back the version below it. Writing the data again creates a copy instead.
- id: no-markers
  type: versions
  title: No delete markers are left under `docs/`
  prefix: docs/
  delete_markers: 0
  hint: A key deleted twice has two delete markers, one above the other.
- id: no-new-versions
  type: versions
  title: No version was added or removed under `docs/` (8 versions, as seeded)
  prefix: docs/
  versions: 8
  hint: The count goes up when data is written again, and down when a DELETE names the version id of a real version (that data is gone for good).
- id: tmp-stays
  type: versions
  title: "`tmp/build.log` stays deleted"
  prefix: tmp/
  current: marker
  hint: Only `docs/` was deleted by mistake.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "`list_object_versions(Prefix='docs/')` returns `Versions` and `DeleteMarkers` separately; each entry has `Key`, `VersionId` and `IsLatest`."
- "`delete_object(Bucket=..., Key=..., VersionId=<the marker's id>)` removes that marker. `delete_objects` does up to 1,000 in one request."
- "Is a marker that is not the latest one still in the way? Look at what becomes current after the top marker goes."
---

Someone ran a cleanup script against the wrong prefix, and `docs/` now looks
empty: `ListObjectsV2` returns nothing and `GetObject` answers `404 NoSuchKey`.
Because the bucket is versioned, none of the actual data was erased.

## How deletes work in a versioned bucket

In a versioned bucket, a `DELETE` *without* a `VersionId` does not remove any
bytes. Instead, it pushes a **delete marker**—a zero-byte tombstone with its
own version id—onto the top of that key's version stack. Plain `GET` and
`ListObjectsV2` look only at the top of each stack, see the delete marker, and
report the object as missing while every real version remains safely stored
underneath:

```text
docs/pricing.csv           docs/roadmap.md
  marker   (IsLatest)        marker   (IsLatest)
  marker                     v3 "# Roadmap (v3)"
  v1 "plan,eur..."           v2 "# Roadmap (v2)"
                             v1 "# Roadmap"
```

To undelete an object, delete the **delete marker** itself by passing its
`VersionId`. The real version underneath immediately becomes current again—with
its original version id, ETag, metadata, and timestamp intact. No bytes are
copied or re-uploaded.

`ListObjectVersions` returns real versions and tombstones in two separate
lists: `Versions` (each with `Size` and `ETag`) and `DeleteMarkers` (no `Size`,
since markers hold no data). Across *both lists combined*, at most one entry
per key has `IsLatest: True`—whichever sits on top of the stack.

## Common traps

- **Restoring by copying or re-uploading.** Copying an old version onto the key
  makes it readable again, but creates a *new* version with a new version id,
  duplicates the stored bytes, and breaks anything tracking the original id.
- **Deleting only the top marker (`IsLatest: True`).** If a key was deleted
  twice, it has two stacked delete markers (like `docs/pricing.csv` above).
  Removing only the top marker exposes the second marker, leaving the object
  hidden.
- **Deleting a real version's id by mistake.** A `DELETE` targeting a version
  from `Versions` permanently destroys those bytes. Only pass `VersionId`
  values taken from `DeleteMarkers`.

## The task

The `data` bucket is versioned. Everything under `docs/` was deleted by
mistake (and one key was deleted twice), while `tmp/build.log` was deleted on
purpose. Restore every object under `docs/` to its original version by removing
its delete markers, and leave `tmp/` untouched.

Run the starter first: it prints every version and delete marker under `docs/`
so you can see the exact stacks before changing anything.
