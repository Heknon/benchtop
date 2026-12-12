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

Someone ran a cleanup script against the wrong prefix, and `docs/` is empty:
listings show nothing, and GET answers `404 NoSuchKey`. The bucket is
versioned, so nothing was actually erased.

In a versioned bucket, a DELETE without a version id does not remove data. It
adds a **delete marker**: a new, empty version on top of the key that says
"deleted". GET and listings look at the top of each key's stack, see the
marker, and act as if the object were gone. The versions underneath are still
stored:

```text
docs/pricing.csv           docs/roadmap.md
  marker   (latest)          marker   (latest)
  marker                     v3 "# Roadmap (v3)"
  v1 "plan,eur..."           v2 "# Roadmap (v2)"
                             v1 "# Roadmap"
```

To undelete, delete the marker itself, by its version id. The version below it
becomes current again, with the version id, ETag, metadata and modification
time it always had. Nothing is uploaded and nothing is copied.

`ListObjectVersions` returns the two kinds of entry in separate lists:
`Versions` (with `Size` and `ETag`) and `DeleteMarkers` (no size; they hold no
data). Both carry `IsLatest`.

### Common traps

- **Restoring by copying.** `copy_object` from an old version, or a new PUT of
  the old bytes, makes the key readable again, but as a new version with a new
  id. The history now holds a copy, the original metadata and timestamps are
  lost, and anything that recorded the version id points at a noncurrent
  version.
- **Removing only the top marker.** A key deleted twice has two markers.
  Remove the top one and the next marker becomes current: the object still
  looks deleted.
- **Deleting by the wrong version id.** A DELETE with the id of a real version
  removes that data permanently. Delete markers have no size and appear only in
  `DeleteMarkers`; use those ids and no others.

### The task

The `data` bucket is versioned. Everything under `docs/` was deleted by
mistake, one key twice. `tmp/build.log` was deleted on purpose. Restore every
object under `docs/` with its original version, and leave `tmp/` alone.

The starter prints each version and marker under `docs/`. Read its output
before you change anything: it shows the stacks above.
