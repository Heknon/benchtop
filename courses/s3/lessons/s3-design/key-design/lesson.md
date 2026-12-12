---
title: Key names and how stores spread them
summary: How AWS S3 and Ceph RGW split a bucket's keys internally, and what that means for prefixes, hot spots and listings.
kind: quiz
minutes: 7
stage: judgment
concepts: [key-design, bucket-index, compatibility]
assumes: [Keys, prefixes and the folder illusion]
sources:
- "target/ceph/rgw-options.txt#rgw_max_objs_per_shard"
- "target/ceph/rgw-options.txt#rgw_dynamic_resharding"
- "target/ceph/rgw-options.txt#rgw_reshard_thread_interval"
- "api:/admin/bucket?stats"
quiz:
  questions:
  - id: hot-prefix-aws
    prompt: |
      On AWS S3, an ingest service writes about 9,000 objects a second at
      peak, every key under the day's prefix:

      ```
      ingest/2026-12-12/0f3a91c2.json
      ingest/2026-12-12/77b0e4d1.json
      ```

      At peak it gets 503 SlowDown on a share of its PUTs. Which change
      addresses the cause?
    options:
    - {id: daily, label: "Create a new bucket every day, so each day's writes start in an empty bucket"}
    - {id: multipart, label: "Send each object as a multipart upload, so the store receives smaller requests"}
    - {id: spread, label: "Put a short hash before the date: `ingest/<0-f>/2026-12-12/...`, 16 prefixes"}
    - {id: shorter, label: "Drop the date from the keys and keep only the hash, so the keys get shorter"}
    answer: spread
    explanation: "AWS S3 scales request capacity per prefix (its documentation gives at least 3,500 writes a second per prefix) and splits a busy prefix only over time. Every write going to one date prefix puts all 9,000 a second on one partition. Sixteen hashed prefixes give it sixteen places to split. Dropping the date would work for writes too, but costs every reader the ability to list a day."
  - id: hot-prefix-rgw
    prompt: |
      The same service moves to Ceph RGW, keeping its keys,
      `ingest/2026-12-12/<hash>.json`. The bucket's index has 11 shards. How
      are a day's writes spread over the index?
    options:
    - {id: one, label: "On one shard: keys that share a prefix share a shard until the shard is split"}
    - {id: hash, label: "Over all 11 shards: each key's shard comes from a hash of the whole key name"}
    - {id: newest, label: "On the last shard: shards hold ranges of key order, and new dates sort last"}
    - {id: delimiter, label: "Over the shards for `ingest/`: the store shards by the first part before a `/`"}
    answer: hash
    explanation: "RGW picks a key's index shard from a hash of its name, so consecutive keys land on different shards whatever their prefix. The hashed prefix that helps on AWS is harmless on RGW but buys nothing there for the index, and it makes listing a day 16 listings. The advice \"spread your prefixes\" is AWS-specific; check how your store partitions before paying its cost."
  - id: growth
    prompt: |
      On this lab, `rgw_max_objs_per_shard` is 100,000 and
      `rgw_dynamic_resharding` is true. A bucket created with 11 index shards
      grows to 3 million objects. What does the gateway do?
    options:
    - {id: refuse, label: "Refuses new writes once the bucket reaches 1.1 million objects (11 x 100,000)"}
    - {id: hide, label: "Keeps writing, but listings stop returning objects past the 1.1 millionth"}
    - {id: nothing, label: "Nothing changes: the setting only limits how many keys one listing page returns"}
    - {id: reshard, label: "Moves the index to more shards in the background once a shard passes its target"}
    answer: reshard
    explanation: "Dynamic resharding queues a bucket whose shards exceed the target, and a background thread (every `rgw_reshard_thread_interval`, 600 s here) rewrites its index across more shards. On a bucket with millions of objects this takes time, and writes to the bucket can be delayed while it runs. If you know a bucket will be huge, ask the operator to create it with enough shards up front. Without dynamic resharding (some multisite setups on older releases), large buckets keep too few shards and slow down."
  - id: listing-cost
    prompt: |
      A bucket on RGW holds 20 million objects over 211 index shards. Which
      request does the shard count make more expensive for the gateway?
    options:
    - {id: get, label: "A GetObject: the gateway scans the shards until it finds the key"}
    - {id: put, label: "A PutObject: each new key is written to the index on every shard"}
    - {id: list, label: "A ListObjectsV2 page: an ordered listing reads from every shard and merges"}
    - {id: head, label: "A HeadObject: metadata lookups are answered from a merged copy of all shards"}
    answer: list
    explanation: "A GET, HEAD or PUT touches one shard, found by hashing the key. An ordered listing must return keys in order, and each shard holds an unordered hash share of them, so the gateway asks every shard for its next keys and merges. That is why a lookup should compute a key or read an index rather than list (the lesson on finding objects without listing), and why RGW also offers an unordered listing extension for jobs that only need every key once."
hints:
- A store has to keep an index of every key in a bucket, and split it so no single part holds them all. The question is how it chooses the part for a key.
- "Splitting by key ranges keeps neighbouring keys together. Splitting by a hash of the key scatters them. Ask which requests touch one part, and which touch all of them."
---

You pick a key scheme once and live with it for years: every program that
writes, reads or lists the bucket builds on it. Advice about key names is
everywhere ("randomize your prefixes", "never use dates first") and much of
it comes from one store, at one point in its history. To judge it, you need
to know what a key is to the store underneath.

### Every bucket has an index

A bucket is a flat map from key to object. To find an object by key and to
list keys in order, the store keeps an **index** of the bucket's keys. A
large bucket's index is too big for one place, so it is split into parts,
and each part has its own capacity for requests. How a store chooses the part
for a key decides where load goes:

```text
by key range:   [a ... f] [g ... m] [n ... s] [t ... z]
                 neighbours stay together; a busy range is one part

by key hash:    shard = hash(key) % shards
                 neighbours scatter; every part holds every range
```

### Two stores, two schemes

**AWS S3** partitions by key prefix. Its documentation states request rates
per prefix and describes splitting a prefix that stays busy; the split
follows load, and takes time.

**Ceph RGW** keeps each bucket's index in **shards**, a number set per
bucket. A new bucket on this lab has 11 shards (from
the Admin Ops bucket stats, `num_shards`). Gateway options, quoted in the
questions, govern what happens to the shard count as the bucket grows.

**StorageGRID** and other stores have their own index designs and document
their own guidance; the questions below are about the two this course can
show.

### What the scheme decides

The partitioning scheme decides which requests a key layout makes cheap or
expensive: whether many writes to keys that sort together compete for one
part, and how much work a listing in key order is. Answer the questions with
the two diagrams above in mind.
