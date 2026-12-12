---
title: Finding objects without listing
summary: Look invoices up by id with a key you can compute and an index written once, instead of a listing per lookup.
kind: code
minutes: 8
stage: failure
sources:
- "target/botocore/data/s3/service-2.json#ListObjectsV2"
- "target/botocore/data/s3/service-2.json#GetObject"
concepts: [listing-at-scale, key-design]
assumes: [Every page of a listing]
runtime: {timeout: 60}
s3:
  buckets:
  - name: data
    objects:
    - generate:
        count: 800
        key: "invoices/{cust}/{day}/inv-{i:05d}.json"
        json: {id: "inv-{i:05d}", customer: "{cust}", issued: "{day}", amount_cents: "{amt}"}
        content_type: application/json
        vars:
          cust: [alder, birch, cobalt, delta, ember, fjord, garnet, harbor, iris, juniper, kestrel, lumen, meridian]
          day: ["2026-03-02", "2026-04-17", "2026-01-09", "2026-05-23", "2026-02-14", "2026-06-30", "2026-03-28", "2026-01-21", "2026-05-05", "2026-04-02", "2026-02-27"]
          amt: [4200, 1250, 980, 15300, 7600, 2210, 560, 3340, 12900, 830, 6475, 2990, 1100, 8450, 370, 5025, 9910]
checks:
- id: lookups
  type: output
  title: All 50 lookups find the right invoice
  json: {found: 50, total_cents: 237570}
  pass: 50 invoices found, 237,570 cents in total.
  fail: The program's report does not match the 50 invoices in `lookups.txt` (50 found, with amounts that add up to a known total).
  hint: Print one JSON line with `found` and `total_cents`, as the starter does.
- id: listing
  type: requests
  title: The whole run lists the bucket at most once
  op: [ListObjectsV2, ListObjects]
  count: {max: 1}
  label: listing
  hint: Count the listing rows in the request list. One walk of `invoices/` is enough to build the index; a lookup should not list.
- id: index
  type: objects
  title: The index is stored at `index/invoices.json` and maps ids to keys
  keys: [index/invoices.json]
  where:
    body_json:
      inv-00007: invoices/harbor/2026-01-21/inv-00007.json
      inv-00791: invoices/lumen/2026-02-27/inv-00791.json
  hint: "The index is one JSON object: invoice id (`inv-00007`) to the full object key."
- id: exit
  type: exit
  title: The program finished without an error
hints:
- The id is the last part of each key, before `.json`. Everything in front of it (customer, date) is what a lookup doesn't know.
- Build the dictionary from one paginated walk of `invoices/`, then `put_object` it as JSON. Lookups read it with one `get_object`.
- A lookup is then a dictionary access and one GET of the invoice.
---

An invoice service stores each invoice at
`invoices/<customer>/<issue date>/<invoice id>.json`. That layout is handy for
"everything for customer X in March", and useless for the question support
asks all day: "show me `inv-00791`". The customer and date are not in the
question, so the only way to find the key is to list `invoices/` and look for
a key that ends in `/inv-00791.json`.

A listing returns at most 1,000 keys per request, in key order, and can't
search for a suffix. On this bucket of 800 invoices that is one request per
lookup. On a bucket of ten million it is 10,000 requests per lookup, and the
lookup gets slower every day the bucket grows. On Ceph RGW each listing page
also reads every index shard of the bucket (a new bucket here has 11) and
merges the results, so a listing is far more work for the gateway than a GET.

### Compute the key, or look it up

An object store is a key-value store. A GET by key costs the same with ten
objects or ten billion; the work is in knowing the key. Two ways to know it:

- **A deterministic key**: build the key from what the reader has. If lookups
  are by invoice id, a layout of `invoices/by-id/inv-00791.json` lets any
  program compute the key. This is the first choice when you design the keys.
- **An index** (a manifest): when the keys already exist and you can't
  recompute them, store a map from what readers know to the key, at a key
  every reader can compute. One listing pass builds it; each lookup is one GET
  of the index (or a cached copy) and one GET of the object.

```text
lookup("inv-00791")
  without:  LIST invoices/ ... scan 800 keys ... GET
  with:     GET index/invoices.json  (once)  ->  GET invoices/lumen/...
```

Whoever writes new invoices then keeps the index current (or writes a small
index object per invoice at `index/by-id/<id>`), the same way a database
index is updated with each insert. A store with an inventory or metadata
search feature can produce such lists for you, but those are vendor features
that differ between AWS S3, Ceph RGW and StorageGRID; a manifest you write
works everywhere.

### The task

`lookups.txt`, next to your program, holds 50 invoice ids. The starter lists
`invoices/` for each one. Change it so that:

1. `build_index()` walks `invoices/` once and stores a JSON object of
   `{invoice id: object key}` at `index/invoices.json`;
2. `load_index()` reads that object back;
3. `lookup()` finds the key in the index and GETs the invoice, without listing.

Keep the last line: the program prints how many invoices it found and their
total, and the checker compares that with the invoices in the bucket.

Run the starter first and look at the request list: 50 `ListObjectsV2` rows,
one per lookup. After your change there should be one listing, one PUT, and
51 GETs.
