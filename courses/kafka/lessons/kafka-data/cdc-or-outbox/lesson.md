---
title: CDC, outbox or produce from the app?
summary: Choose how a service's database changes become events, and what each choice costs.
kind: quiz
stage: judgment
minutes: 6
concepts: [outbox-cdc, connect-basics]
assumes: [Your first connector]
sources:
  - target/kafka-4.3.2-src/connect/runtime/src/main/java/org/apache/kafka/connect/runtime/ConnectorConfig.java
quiz:
  questions:
    - id: dualwrite
      prompt: |
        The orders service commits a row to its database, then calls
        `producer.produce()` and `flush()`. The process is killed between the commit
        and the flush. What do consumers of `orders` see?
      options:
        - {id: missing, label: "The order exists in the database but never appears on the topic"}
        - {id: phantom, label: "The order appears on the topic but the row was rolled back"}
        - {id: both, label: "Both, after the producer retries on restart"}
        - {id: nothing, label: "Nothing unusual; idempotence covers a crash like this"}
      answer: missing
      hint: Which of the two writes had finished when the process died, and does anything remember the other?
      explanation: >-
        The database commit happened; the record was still in the producer's local
        queue and died with the process. Nothing retries it, because nothing
        recorded that it was owed. Producing before the commit has the opposite
        failure: an event for a row that was rolled back. Idempotence only removes
        duplicates from the producer's own retries, within one producer session.
    - id: outbox
      prompt: How does the transactional outbox pattern avoid that gap?
      options:
        - {id: sametx, label: "The event goes into an outbox table in the row's transaction; a relay publishes it"}
        - {id: kafkatx, label: "The database write and the produce run inside one Kafka transaction"}
        - {id: retryloop, label: "The service retries the produce until it succeeds, then commits the row"}
        - {id: compare, label: "A nightly job compares the table with the topic and fills the gaps"}
      answer: sametx
      hint: Which single system can make two writes atomic here?
      explanation: >-
        Only the database can make the row and the event atomic, so the event is
        written to the database too. A relay (a poller, or CDC on the outbox table)
        then publishes it at least once. Consumers must tolerate duplicates, usually by
        the event id. Kafka transactions cover Kafka writes and offsets only; they
        cannot include a database commit.
    - id: cdc
      prompt: |
        A team wants every change to the `customers` table on a topic, including
        changes made by an admin tool and by SQL scripts that do not go through
        the service. Which approach fits?
      options:
        - {id: cdc, label: "Change data capture: a source connector reading the database's log"}
        - {id: app, label: "Produce from the customer service after each write"}
        - {id: outboxonly, label: "An outbox table written by the customer service"}
        - {id: poll, label: "A connector polling the table for rows newer than a timestamp"}
      answer: cdc
      hint: Which approach sees writes that never pass through the service's code?
      explanation: >-
        Only CDC reads the database's own change log, so it captures every committed
        change whoever made it, deletes included. Producing from the app and the outbox
        both see only writes the service makes. Timestamp polling misses deletes and
        updates that do not bump the column, and loses changes between polls when rows
        change twice.
    - id: contract
      prompt: |
        CDC on the `orders` table works, and other teams now consume the topic. The
        database team wants to split `orders` into two tables. What is the risk?
      options:
        - {id: schema, label: "The topic's records follow the table layout, so the split changes every consumer's input"}
        - {id: lag, label: "CDC falls behind during the migration and consumers see stale rows"}
        - {id: order, label: "Changes to the two new tables lose their relative order on the topic"}
        - {id: none, label: "None; the connector hides table changes behind a stable schema"}
      answer: schema
      hint: What defines the shape of a CDC record?
      explanation: >-
        Plain CDC publishes the table as it is: column names, types and layout become
        the event schema, and internal refactoring becomes a breaking change for other
        teams. An outbox decouples the two, because the service writes events in a shape
        it chooses. Many teams use CDC on the outbox table to get both.
    - id: connectpart
      prompt: Where does Kafka Connect fit in the outbox pattern?
      options:
        - {id: relay, label: "As the relay: a source connector reads the outbox table and produces to Kafka"}
        - {id: writer, label: "As the writer: a sink connector inserts the outbox rows"}
        - {id: txn, label: "As the coordinator of the database and Kafka transaction"}
        - {id: nowhere, label: "Nowhere; Connect cannot read from databases"}
      answer: relay
      hint: Which half of the pattern copies data from a database into Kafka?
      explanation: >-
        The service writes the outbox rows itself, in its own transaction. A source
        connector (a JDBC or CDC connector) is the relay that turns those rows into
        records and tracks how far it has read in Connect's offsets, so a restart
        resumes instead of starting over. A transform such as `ValueToKey` can key the
        records by aggregate id on the way.
---

A service that owns a database and publishes events writes to two systems, and no
transaction spans both. Every way of getting the events out decides what happens when
the process dies between the two writes, which writes are seen at all, and whose
schema the consumers end up depending on.

Three approaches come up. **Producing from the application** after (or before) the
database write is the simplest and has a gap between the two. The **transactional
outbox** writes the event into a table in the same database transaction as the
change, and something else publishes it from there. **Change data capture** (CDC)
reads the database's own replication log, through a source connector, and turns each
committed change into a record.

Kafka Connect appears in two of them, as the source connector that reads a table or a
log and keeps its position in Connect's offsets.

## Try it

Answer the questions. For each approach, ask what happens if the process dies between
two steps, and which writes it can see.

### What to look for

Each answer follows from which system commits what, and from who defines the
record's shape.
