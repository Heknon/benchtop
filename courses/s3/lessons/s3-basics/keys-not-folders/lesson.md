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

Your code needs the files in the `reports/2026` folder. You call
`head_object(Key="reports/2026/")` to check the folder exists, and get 404,
although the console shows the folder full of files. You list with the prefix
`reports/2026` and get files from `reports/2026-old/` as well. You count the
results and the count includes "folders". Each surprise has the same cause:
**there are no folders**.

### A flat namespace

A bucket is a flat map from keys to objects. `reports/2026/01/sales.csv` is one
key, a string that happens to contain slashes. No object called `reports/` or
`reports/2026/` has to exist for it. Measured in this lab, a HEAD on a "folder"
with nothing stored under exactly that key answered **404**, even with
hundreds of objects below it.

Folders are drawn by the *listing*, from two parameters of `ListObjectsV2`:

- **`Prefix`**: return only keys that start with this string. It is a plain
  string comparison, not a path: `reports/2026` matches `reports/2026/01/x`
  and `reports/2026-old/x` alike.
- **`Delimiter`**: for each key, cut what follows the prefix at the first
  delimiter, and return everything that shares the cut as one **common
  prefix** instead of the keys.

```text
keys                            Prefix="reports/2026/", Delimiter="/"
reports/2026/summary.pdf    ->  Contents:       reports/2026/summary.pdf
reports/2026/01/sales.csv   ->  CommonPrefixes: reports/2026/01/
reports/2026/01/costs.csv   ->                  (same)
reports/2026/02/sales.csv   ->  CommonPrefixes: reports/2026/02/
```

`Contents` are the "files" at this level; `CommonPrefixes` are the
"subfolders". Without a delimiter you get every key under the prefix, at any
depth: that is how you walk a whole subtree.

### Folder markers

Consoles and some tools create a "folder" by writing a zero-byte object
whose key ends in `/`, such as `reports/2026/03/`. That is the only way an
*empty* folder can exist. It is an ordinary object: it is stored, listed and
counted, and a HEAD on it answers 200. In the lab's evidence run, listing
`tenants/t00/empty-folder/` with itself as the prefix returned the marker
itself.

One more counter to be careful with: **`KeyCount`** in a `ListObjectsV2`
response counts every entry in that response, keys and common prefixes
together. Listing `tenants/` with a delimiter over 10 tenants returned
`KeyCount: 10` and no keys at all.

### The task

The bucket holds a small report tree, with the neighbour `reports/2026-old/`
and two folder markers in it. The starter's three functions are each wrong in
a different way. Fix them so that, for the folder `reports/2026`:

- `subfolders` returns the folders directly inside it (as the listing returns
  them, ending in `/`, in the store's order),
- `files` returns the objects directly inside it, without folder markers,
- `count_objects` returns how many objects are under it at any depth,
  without folder markers.

The program prints the three results as one JSON line. The checks compare it
with what the bucket holds.

### Common traps

- **A prefix without the trailing slash.** `reports/2026` takes in
  `reports/2026-old/` and anything else that starts with those characters.
- **Counting `KeyCount`.** It counts common prefixes as entries, and markers
  as objects.
- **Counting markers as files.** A key that ends in `/` is the console's
  drawing of a folder, not data.
