---
title: Which guarantee does this code give?
summary: Read a consumer or producer and say whether it can lose records, repeat them, or neither, and what would change the answer.
kind: quiz
stage: judgment
minutes: 6
concepts: [delivery-semantics]
assumes: [Commit after processing]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#ENABLE_AUTO_COMMIT_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG
quiz:
  questions:
    - id: commitfirst
      prompt: |
        ```python
        msg = consumer.poll(1.0)
        consumer.commit(message=msg, asynchronous=False)
        send_receipt_email(json.loads(msg.value()))
        ```
        The process is killed now and then. What can happen to a receipt?
      options:
        - {id: lost, label: "It can be lost, but never sent twice: at most once"}
        - {id: twice, label: "It can be sent twice, but never lost: at least once"}
        - {id: both, label: "It can be lost or sent twice, depending on where the kill lands"}
        - {id: neither, label: "Neither, because the commit is synchronous"}
      answer: lost
      explanation: "The commit is done before the side effect. A kill after the commit and before the email loses that receipt; the restart begins after it. Nothing is ever processed twice, because the commit always covers a record before work on it starts. In this course's commit lab, committing before processing lost 41 orders to one kill."
    - id: commitafter
      prompt: |
        ```python
        msg = consumer.poll(1.0)
        send_receipt_email(json.loads(msg.value()))
        consumer.commit(message=msg, asynchronous=False)
        ```
        Same process, same kills. What now?
      options:
        - {id: twice, label: "A receipt can be sent twice, but none is lost: at least once"}
        - {id: lost, label: "A receipt can be lost, but none is sent twice: at most once"}
        - {id: exactly, label: "Each receipt is sent exactly once, because each record is committed on its own"}
        - {id: both, label: "A receipt can be lost or sent twice, because commits can fail"}
      answer: twice
      explanation: "A kill after the email and before the commit replays that record: one duplicate email. Committing per record makes the window small, not empty. A failed synchronous commit raises, so the loop stops instead of moving on; the record is then processed again, which is again a duplicate, not a loss."
    - id: autocommit
      prompt: |
        ```python
        consumer = Consumer({..., "enable.auto.commit": True})   # every 5 s by default
        while True:
            for msg in consumer.consume(100, 1.0):
                apply_payment(json.loads(msg.value()))           # 60 ms each
        ```
        What can a kill do to payments?
      options:
        - {id: both, label: "Lose some and repeat others: the background commit is not tied to processing"}
        - {id: twice, label: "Only repeat some, since auto-commit commits what was processed"}
        - {id: lost, label: "Only lose some, since auto-commit commits ahead of processing"}
        - {id: none, label: "Nothing: auto-commit commits on close, and a killed consumer never closes"}
      answer: both
      explanation: "Auto-commit commits the position, periodically, in the background. `consume(100)` moves the position past the whole batch at once, so a commit in the middle of the batch covers payments not yet applied (lost on a kill), while payments applied after the last commit are applied again. In this course's commit lab, a starter like this lost 40 orders to one kill."
    - id: idempotentsink
      prompt: |
        The at-least-once loop from the second question, but `apply_payment` inserts by
        `payment_id` and ignores an id it already has. What does the ledger end up with
        after kills and replays?
      options:
        - {id: once, label: "Each payment once: replays reach the sink and change nothing"}
        - {id: lost, label: "Some payments missing, because replays are now skipped"}
        - {id: twice, label: "Duplicates, because the consumer still reads records twice"}
        - {id: depends, label: "It depends on whether the producer used enable.idempotence"}
      answer: once
      explanation: "The consumer still receives some records twice; the sink absorbs them. At-least-once delivery plus an idempotent side effect gives an exactly-once effect. In the idempotent-sink lab, a crash and 50 producer duplicates ended with 550 rows for 550 payments. Producer idempotence does not matter here: the sink dedupes whatever arrives."
    - id: producer
      prompt: |
        An order service produces with `enable.idempotence=true`. It crashes after
        `produce()` but before it records that the order was published, restarts, and
        produces the same order again. How many copies are on the topic?
      options:
        - {id: two, label: "Two: idempotence covers the producer's own retries, not a new producer sending again"}
        - {id: one, label: "One: the broker drops the second copy because the producer is idempotent"}
        - {id: one-key, label: "One, if both copies have the same key, since the broker deduplicates by key"}
        - {id: zero, label: "None of the second: the broker fences the restarted producer"}
      answer: two
      explanation: "The broker deduplicates by producer id and sequence number. \"Exactly one copy of each message\" is about retries of a send within one producer session; a restarted process gets a new producer id, and its send is a new message. Fencing needs a transactional id. Deduplicating this case is the consumer's job, by order id."
---

**At most once**, **at least once** and **exactly once** describe what happens
to a record's effect when something fails: a process is killed, a request
times out, a partition moves. They are not settings. They come from the order
of two things in your code:

- the **side effect**: the row, the email, the record written to another topic;
- the **position** you record: a committed offset, an acknowledged send.

Ask where a kill can land relative to those two, and what the restart does
next. If the restart can skip an effect that never happened, records can be
lost. If it can redo an effect that already happened, records can repeat.
"Exactly once" means neither, for that effect, and it usually takes either an
idempotent effect or one transaction that covers both the effect and the
position.

Kafka's settings each cover one piece. `enable.auto.commit` commits the
consumer's position "periodically in the background", whatever your code has
done with the records. `enable.idempotence` makes the broker drop the
producer's own retries. Neither says anything about your database or your
email server.

```text
poll --> [effect] --> [record position] --> poll
           ^ kill here: ?        ^ kill here: ?
```

## Common traps

- **Reading "exactly once" as a property of Kafka.** It is a property of a
  path through your code, including the side effect.
- **Counting on a synchronous commit.** It narrows the window; it does not
  remove it.
- **Thinking duplicates only come from consumers.** Producers that resend
  after a crash write duplicates too.
