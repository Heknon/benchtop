---
title: When exactly-once is worth it
summary: Decide where Kafka transactions buy you something, where an idempotent consumer is enough, and where neither reaches.
kind: quiz
stage: judgment
minutes: 6
concepts: [delivery-semantics, transactions, eos-pipeline, streams-eos]
assumes: [Consume, transform, produce exactly once]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#PROCESSING_GUARANTEE_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#TRANSACTIONAL_ID_CONFIG
quiz:
  questions:
    - id: email
      prompt: |
        A consumer reads `orders` and sends a confirmation email for each one. A colleague
        proposes turning on transactions so customers never get two emails. What do
        transactions change here?
      options:
        - {id: nothing, label: "Nothing for the emails: the mail server is outside any Kafka transaction"}
        - {id: fixes, label: "They fix it: a record processed inside a transaction is never processed twice"}
        - {id: half, label: "They halve the duplicates, because only the produce side is covered"}
        - {id: needsrc, label: "They fix it, as long as the consumer also uses read_committed"}
      answer: nothing
      explanation: "A Kafka transaction covers writes to Kafka partitions, including the consumer's offsets. An email is sent the moment you call the mail API; an abort cannot unsend it, and a replay sends it again. The fix is on the email side: a sent-emails table keyed by order id, or an email provider that deduplicates on an idempotency key."
    - id: pipeline
      prompt: |
        A service reads `payments`, converts currencies, and writes `payments-eur`, which
        a ledger reads. Duplicates in `payments-eur` would double-count money, and records
        carry no unique id the ledger could use. Which fits best?
      options:
        - {id: txn, label: "Consume-transform-produce with transactions, and read_committed in the ledger"}
        - {id: idemprod, label: "An idempotent producer, since it already prevents duplicate records"}
        - {id: commitfast, label: "Committing offsets after every record, to keep the replay window to one record"}
        - {id: alo, label: "At-least-once, since a few duplicates are acceptable in money flows"}
      answer: txn
      explanation: "Input and output are both Kafka, and nothing downstream can deduplicate: this is the case transactions exist for. In the consume-transform-produce lab, a kill mid-batch left 400 committed invoices for 400 orders; committing with the consumer after the transaction left 450. An idempotent producer only covers retries within one producer session, and a per-record commit narrows the window without closing it."
    - id: streams
      prompt: |
        A Kafka Streams app aggregates clicks into per-minute counts. What does
        `processing.guarantee=exactly_once_v2` give it, compared with the default?
      options:
        - {id: state, label: "Output records, state store changelogs and input offsets committed together in one transaction"}
        - {id: dedupe, label: "Deduplication of input records that the producer of `clicks` wrote twice"}
        - {id: sinks, label: "Exactly-once writes to the database a sink connector loads the counts into"}
        - {id: latency, label: "Lower latency, because records are committed as soon as they are processed"}
      answer: state
      explanation: "With exactly_once_v2, Streams wraps each task's output, its changelog writes and its input offsets in a transaction, so a crash cannot apply a click to a count twice. The default is at_least_once. Duplicates already on the input topic are separate records; Streams counts both. And the cost is latency, not a gain: output becomes visible to read_committed readers only at each commit (`commit.interval.ms`, 100 ms under exactly-once)."
    - id: dbsink
      prompt: |
        A consumer writes `shipments` into a Postgres table. You want each shipment in the
        table exactly once, across crashes. Which approach gets you there?
      options:
        - {id: upsert, label: "Insert keyed by shipment id with ON CONFLICT DO NOTHING, or store offsets in the same database transaction"}
        - {id: txnid, label: "Give the consumer a transactional.id, so its database writes join the Kafka transaction"}
        - {id: readcommitted, label: "Set isolation.level=read_committed, so each record is delivered exactly once"}
        - {id: eosv2, label: "Use exactly_once_v2 on the consumer, which extends transactions to sinks"}
      answer: upsert
      explanation: "The table is outside Kafka, so the guarantee has to be built at the table: an idempotent write keyed by an id that comes from the record, or the offset stored in the same database transaction as the row and used to seek on assignment. read_committed filters aborted records; it does not stop redelivery. transactional.id and exactly_once_v2 apply to producers and Streams, not to your database."
    - id: cost
      prompt: |
        Which cost do you take on when you turn a pipeline into a transactional one?
      options:
        - {id: latency, label: "Output becomes visible to read_committed readers only when each transaction commits"}
        - {id: noorder, label: "Records within a partition may be reordered by the transaction coordinator"}
        - {id: halfthroughput, label: "Every record is written twice, once as data and once as a commit marker"}
        - {id: oneproducer, label: "Only one transactional producer may write to a topic at a time"}
      answer: latency
      explanation: "Readers with read_committed wait for the commit, so latency grows with the transaction length; and one open transaction holds back the last stable offset for everyone, as the hanging-transaction lesson showed. Markers are one control record per partition per transaction, not one per record. Order within a partition is kept, and many transactional producers can write to one topic."
---

"Kafka has exactly-once" is true and narrower than it sounds. Kafka's
transactions make a set of writes to Kafka partitions atomic: output records,
and the consumer offsets that say which input produced them. Two things follow
from that, and most decisions come down to them.

**Where do the side effects go?** If every effect of processing a record is a
write to Kafka, one transaction can cover all of them. If an effect leaves
Kafka (a row in a database, a call to a payment provider, an email), the
transaction does not reach it. There, exactly-once means making that effect
idempotent, or putting the position in the same place as the effect.

**Who reads the output?** A transaction's records are on the partition before
the commit. Only consumers with `isolation.level=read_committed` skip the
aborted ones and wait for the commit. A downstream reader with the Java default
sees everything.

Transactions also cost something: a `transactional.id` to manage per writer,
latency up to each commit, and one more way to stall readers when a
transaction stays open. Kafka Streams hides the mechanics behind one setting,
`processing.guarantee`, whose default is `at_least_once`.

## Common traps

- **Turning on transactions to stop duplicate emails.** The email is not a
  Kafka write.
- **Forgetting the readers.** A transactional producer with read_uncommitted
  consumers gives them the aborted records.
- **Paying for exactly-once where duplicates are harmless.** Metrics,
  caches and idempotent upserts absorb repeats for free.
