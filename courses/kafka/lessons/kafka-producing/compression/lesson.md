---
title: Compression on the wire
summary: Compress a producer's batches with zstd and measure the bytes it sends.
kind: code
stage: options
minutes: 7
concepts: [batching-compression]
assumes: [Linger, batch size and throughput]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#COMPRESSION_TYPE_CONFIG
  - target/kafka_2.13-4.3.2/bin/kafka-dump-log.sh
kafka:
  topics:
    - {name: order-snapshots, partitions: 3}
runtime:
  timeout: 45
hints:
  - The check reads `brokers.*.txbytes` from your producer's statistics, the bytes it sent to all brokers. Compare it with the 1.77 MB the starter sends.
  - "One producer setting compresses every batch; `ProducerConfig` lists its values."
checks:
  - id: intact
    type: records
    title: "All 5000 snapshots arrive as readable JSON"
    topic: order-snapshots
    count: 5000
    format: json
    pass: "`order-snapshots` holds all 5000 snapshots, each readable JSON: consumers decompress without being told."
  - id: wire
    type: stats
    title: The producer sends under 260 KB for the 5000 snapshots
    client: producer
    path: "brokers.*.txbytes"
    agg: sum
    value: {gt: 50000, lt: 260000}
    hint: That is the bytes sent to all brokers for 5000 snapshots; the goal is under 260000.
    pass: "Your producer sent under 260 KB to the brokers (zstd measured about 190 KB here, against 1.77 MB uncompressed)."
---

An order service publishes a full snapshot of each order on every change. The
JSON is verbose and repetitive: the same field names, the same currency and
address, a few hundred bytes per record. At peak the producers saturate the
network link to the cluster, and the brokers' disks fill faster than planned.

A producer can compress what it sends. `compression.type` takes `none` (the
default), `gzip`, `snappy`, `lz4` or `zstd`. As `ProducerConfig` puts it,
"compression is of full batches of data": the producer compresses each batch
of records for one partition as a unit, so repeated field names across records
compress away. The broker stores the batch as it arrived, still compressed,
and consumers decompress it; neither needs to be told the codec, which is
written in the batch header.

```text
producer: [r1 r2 r3 ... r40] --zstd--> one small batch --> broker disk
consumer: fetches the batch, decompresses, hands out r1 ... r40
```

Bigger batches compress better, so compression and `linger.ms` work together.
The codecs differ in ratio and CPU: `zstd` and `gzip` compress most, `lz4` and
`snappy` are faster with less gain. On this lab, 5000 snapshots cost these
bytes on the wire:

| `compression.type` | bytes sent |
|---|---|
| `none` | about 1 770 000 |
| `lz4` | about 330 000 |
| `zstd` | about 190 000 |

To check what is on disk, `kafka-dump-log.sh --files <segment>.log` on a broker
prints each batch with its `compresscodec`. Here the producer's own statistics
report it: `brokers.<id>.txbytes` is what it sent to each broker.

```python
Producer(kafkalab.client_config(compression_type="zstd", linger_ms=20))
```

## Common traps

- **Compressing tiny batches.** With no linger and low traffic each batch holds
  one record, and compression barely helps; the gain comes from many similar
  records per batch.
- **Compressing already-compressed data.** Images, encrypted payloads or
  gzipped files gain nothing and cost CPU.
- **Expecting consumers to configure it.** They don't; the codec travels with
  each batch. Only very old clients lacked support for `zstd`.

## Try it

The starter publishes 5000 order snapshots with `linger.ms=20` and reports its
statistics. Compress its batches with `zstd`.

### What to look for

The same 5000 records on the topic, and the run's statistics showing roughly a
ninth of the bytes the starter sent.
