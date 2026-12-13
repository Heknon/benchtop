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
`invoices/<customer>/<issue date>/<invoice id>.json`. That layout is great for
"show me customer X's invoices in March," and terrible for the question support
asks all day: "show me `inv-00791`." Because support does not know the customer
or date, the only way to find the object is to list `invoices/` and scan for a
key ending in `/inv-00791.json`.

`ListObjectsV2` returns at most 1,000 keys per request in sorted order and
cannot search by suffix. On 800 invoices that is one listing per lookup; on
10 million invoices it is **10,000 serial requests per lookup**, getting slower
every day. Worse, on stores like Ceph RGW that shard a bucket's index across
multiple internal partitions, every ordered listing must fan out to *every*
shard and merge the results—making listing far heavier than a direct `GET`.

## Compute the key, or look it up

An object store is a key-value store: a `GET` by exact key costs the same
whether the bucket holds ten objects or ten billion. The entire trick is
knowing the key without scanning:

- **Deterministic keys (first choice).** Build the key from what callers
  already know. Storing invoices at `invoices/by-id/inv-00791.json` lets any
  service compute the key in one line with zero listing.
- **An index / manifest (when keys already exist).** Store a lookup map at a
  well-known key (`index/invoices.json`). One listing pass builds it; every
  subsequent lookup is one `GET` of the index (or a cached copy) plus one `GET`
  of the invoice.

```text
lookup("inv-00791")
  without:  LIST invoices/ ... scan every key ... -> GET
  with:     GET index/invoices.json (once)        -> GET invoices/lumen/...
```

For live writes, note that multiple writers updating a single shared
`index/invoices.json` concurrently will overwrite each other—so multi-writer
systems either store the index in a database or write one tiny pointer object
per id (`index/by-id/<id>`).

## The task

`lookups.txt` (next to your program) lists 50 invoice IDs. The starter runs a
separate `ListObjectsV2` for each one. Refactor it so that:

1. `build_index()` walks `invoices/` **once** and writes a JSON map of
   `{invoice_id: full_key}` to `index/invoices.json`.
2. `load_index()` reads that index back from the store.
3. `lookup()` resolves each ID from the index and fetches the invoice directly
   with `GetObject`, with zero listing calls.

Keep the final JSON summary line (`found` and `total_cents`).

### What to look for

Run the starter first and check the request list: 50 `ListObjectsV2` requests.
After your fix, you should see **1** `ListObjectsV2`, **1** `PutObject`, and
**51** `GetObject` requests.
