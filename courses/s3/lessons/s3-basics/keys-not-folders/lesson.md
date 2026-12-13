---
title: Keys, prefixes and the folder illusion
summary: List a "folder", its "subfolders" and everything under it, in a namespace that has no folders at all.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ListObjectsV2"
- "target/botocore/data/s3/service-2.json#CommonPrefix"
concepts: [object-model, prefixes-delimiters]
assumes: [Your first object]
runtime: {timeout: 30}
s3:
  buckets:
  - name: data
    objects:
    - {key: reports/2025/12/sales.csv, body: "month,total\n2025-12,39100\n"}
    - {key: reports/2026/, body: ""}
    - {key: reports/2026/summary.pdf, body: "%PDF-1.7 summary 2026"}
    - {key: reports/2026/01/sales.csv, body: "month,total\n2026-01,41800\n"}
    - {key: reports/2026/01/costs.csv, body: "month,total\n2026-01,22050\n"}
    - {key: reports/2026/02/sales.csv, body: "month,total\n2026-02,40300\n"}
    - {key: reports/2026/03/, body: ""}
    - {key: reports/2026-old/sales.csv, body: "month,total\n2026-01,40000\n"}
    - {key: reports/2026-old/costs.csv, body: "month,total\n2026-01,21000\n"}
checks:
- id: subfolders
  type: output
  title: "`subfolders` lists the three folders directly inside `reports/2026`"
  json: {subfolders: [reports/2026/01/, reports/2026/02/, reports/2026/03/]}
  pass: "`subfolders` is `01/`, `02/` and `03/`, the empty one included."
  hint: With a delimiter, everything between the prefix and the next `/` is rolled up into one common prefix.
- id: files
  type: output
  title: "`files` lists the one object directly inside `reports/2026`"
  json: {files: [reports/2026/summary.pdf]}
  pass: "`files` is `reports/2026/summary.pdf` alone."
  hint: A zero-byte object whose key ends in `/` is how consoles draw an empty folder. It is an object, and it lists itself.
- id: objects
  type: output
  title: "`objects` counts the four real objects anywhere under `reports/2026`"
  json: {objects: 4}
  pass: "`objects` is 4: two in `01/`, one in `02/`, and `summary.pdf`."
  hint: "`KeyCount` counts every entry in the response, common prefixes and markers included."
- id: neighbour
  type: output
  title: "`reports/2026-old/` is not treated as part of `reports/2026`"
  not_contains: "2026-old"
  fail: "Your output names `reports/2026-old/`, a neighbour of `reports/2026/`, not something inside it."
  pass: Nothing from `reports/2026-old/` leaked into the results.
  hint: A prefix matches the start of a key, character by character. `reports/2026` is also the start of `reports/2026-old/sales.csv`.
- id: exit
  type: exit
  title: The program finished without an error
hints:
- "Start from the prefix `reports/2026/`, with the slash."
- "`list_objects_v2(..., Prefix=p, Delimiter='/')` returns `Contents` (keys at this level) and `CommonPrefixes` (one entry per subfolder)."
- "Without `Delimiter`, a listing returns every key under the prefix, at any depth. Skip keys that end in `/`."
---

Your code needs the files inside `reports/2026`. You call
`head_object(Key="reports/2026/")` to check that the folder exists and get a
404—even though the web console shows it full of files. Next, you list with
`Prefix="reports/2026"` and accidentally pull in files from `reports/2026-old/`.
Finally, you read `KeyCount` and the number does not match the files you see.

Every one of those surprises has the same root cause: **S3 has no folders**.

## A flat namespace

A bucket is a flat key-value map from strings to objects.
`reports/2026/01/sales.csv` is just a single string key that happens to contain
`/` characters. No parent objects named `reports/` or `reports/2026/` need to
exist for it. Calling `HEAD` on `reports/2026/` returns **404** unless someone
explicitly stored an object under that exact key.

The illusion of folders is created on the fly when you call `ListObjectsV2`
with two parameters:

- **`Prefix`**: filter to keys that start with this exact string. It is a
  character-by-character match, not a path lookup, so `reports/2026` matches
  both `reports/2026/01/sales.csv` and `reports/2026-old/sales.csv`.
- **`Delimiter`**: take the part of each matching key *after* the prefix, cut
  at the first delimiter (usually `/`), and collapse all keys sharing that cut
  into a single **common prefix** instead of listing them individually.

```text
Bucket keys                 Prefix="reports/2026/", Delimiter="/"
--------------------------  -------------------------------------
reports/2026/               -> Contents:       reports/2026/   (marker!)
reports/2026/summary.pdf    -> Contents:       reports/2026/summary.pdf
reports/2026/01/sales.csv   -> CommonPrefixes: reports/2026/01/
reports/2026/01/costs.csv   ->   (rolled into reports/2026/01/)
reports/2026/02/sales.csv   -> CommonPrefixes: reports/2026/02/
reports/2026/03/            -> CommonPrefixes: reports/2026/03/ (empty!)
reports/2026-old/sales.csv  -> (excluded by the trailing "/" in Prefix)
```

Think of `Contents` as the objects directly at this level and `CommonPrefixes`
as the "subfolders". If you omit `Delimiter`, the store returns every key under
the prefix at *any* depth—which is how you walk an entire subtree.

## Folder markers and `KeyCount`

Because empty folders cannot exist in a flat map, web consoles and some tools
fake them by writing a zero-byte object whose key ends in `/`, like
`reports/2026/` or `reports/2026/03/`.

A folder marker is still an ordinary object: it is stored, counted, returns
`200` on `HEAD`, and shows up in `Contents` when you list its own prefix (as
`reports/2026/` does in the diagram above). If you only want real data files,
skip keys that end with `/`.

Also watch out for **`KeyCount`** in a `ListObjectsV2` response: it counts
every entry returned in that response—real objects, folder markers, and
`CommonPrefixes` combined. Listing a prefix that contains 10 subfolders and 0
direct files returns `KeyCount: 10`, even if those 10 subfolders hold thousands
of objects inside them.

## The task

The bucket holds a small report tree, including a neighbouring
`reports/2026-old/` prefix and two zero-byte folder markers. The starter's
three functions each fall into one of the traps above. Fix them so that for
`reports/2026`:

- `subfolders` returns the folders directly inside it (ending in `/`, in the
  order the store returns them),
- `files` returns the real objects directly inside it, excluding folder
  markers,
- `count_objects` returns the total number of real objects anywhere under it at
  any depth, excluding folder markers.

The program prints the three results as one JSON line, and the checks compare
them against the bucket.

## Common traps

- **Omitting the trailing slash on `Prefix`.** `reports/2026` also matches
  `reports/2026-old/` and any other key starting with those characters.
- **Using `KeyCount` as an object count.** It counts `CommonPrefixes` as single
  entries and includes folder markers.
- **Treating folder markers as real files.** A zero-byte key ending in `/` is
  only a console's placeholder for a folder, not application data.
