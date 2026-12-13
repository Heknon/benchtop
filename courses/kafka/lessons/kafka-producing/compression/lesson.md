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

An order service publishes a full JSON snapshot of each order on every status
change. Every record repeats the same field names (`order_id`, `price_cents`,
`shipping_address`) and common values (`EUR`, `NL`, `Utrecht`) over and over.
At peak traffic, producers saturate the network link to the cluster, follower
replication lags, and broker disks fill far faster than planned.

Kafka solves this with **batch-level compression**. Instead of compressing one
record at a time, the producer compresses an entire sealed batch for a
partition as a single block. Because dozens of similar JSON records sit side
by side inside the same batch, repeated keys and strings collapse into tiny
back-references.

```text
Producer: [r1, r2 ... r40] --zstd--> [hdr|small batch]
                                           |
Broker:   writes compressed batch straight to disk & replicas
                                           |
Consumer: fetches batch, reads hdr, decompresses -> r1..r40
```

Crucially, the compression travels end to end without extra setup:

- **Broker:** stores the compressed batch as received (by default, brokers do
  not decompress and recompress it), saving disk I/O, page cache, and
  replication bandwidth.
- **Consumer:** reads the codec tag stored in the batch header and decompresses
  transparently. Consumers never need a `compression.type` setting.

Set `compression.type` on the producer to one of `none` (the default), `lz4`,
`snappy`, `zstd`, or `gzip`:

- **`lz4` / `snappy`**: lowest CPU cost, moderate compression ratio.
- **`zstd`**: strong compression ratio with fast decompression—often the best
  default for JSON and text payloads.
- **`gzip`**: high compression ratio, but noticeably higher CPU usage.

On this lab's 5,000 order snapshots with `linger.ms=20`, the total wire bytes
sent to all brokers (`brokers.<id>.txbytes` in librdkafka's statistics) compare
like this:

| `compression.type` | bytes sent |
|---|---|
| `none` | ~1,770,000 |
| `lz4` | ~330,000 |
| `zstd` | ~190,000 |

```python
Producer(kafkalab.client_config(compression_type="zstd", linger_ms=20))
```

On a broker, you can also verify what is stored on disk with
`kafka-dump-log.sh --files <segment>.log`, which prints each batch's
`compresscodec`.

> [!TIP]
> Compression and `linger.ms` amplify each other. A batch of 40 similar JSON
> records compresses far better than 40 single-record batches because the
> compressor can deduplicate shared field names across the whole batch.

## Common traps

- **Turning on compression with tiny batches.** With `linger.ms=0` on a
  low-traffic topic, each batch holds one or two records; compression pays CPU
  overhead for little size reduction.
- **Compressing already-compressed bytes.** JPEG images, encrypted blobs, or
  pre-gzipped payloads have almost no redundancy left—compressing them burns
  producer CPU while sometimes making batches slightly larger.
- **Configuring compression on consumers.** Consumers detect the codec from
  the batch header automatically. Only very old clients lacked `zstd` support.

## Try it

The starter publishes 5,000 order snapshots with `linger.ms=20` and reports
client statistics. Enable `zstd` compression on the producer so the batches
shrink on the wire.

### What to look for

All 5,000 snapshots still arrive as valid JSON on `order-snapshots`, and the
run's `brokers.*.txbytes` statistic drops from ~1.77 MB to under 260 KB
(roughly a ninth of the uncompressed traffic).
