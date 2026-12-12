---
title: Compatibility modes and upgrade order
summary: Which schema changes each compatibility level accepts, and which side has to deploy first.
kind: quiz
stage: judgment
minutes: 6
concepts: [schema-evolution]
assumes: [Evolving a schema safely]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/schema_registry/schema_registry_client.py
quiz:
  questions:
    - id: forward
      prompt: |
        The `payments-value` subject is set to `FORWARD`. The payments team adds
        `{"name": "provider", "type": "string"}` (no default) to its schema. The
        registry accepts version 2. Who should deploy first?
      options:
        - {id: producers, label: The producers that write version 2, then the consumers}
        - {id: consumers, label: The consumers that read with version 2, then the producers}
        - {id: together, label: Both at the same moment; any gap breaks someone}
        - {id: either, label: Either side; the registry made the order irrelevant}
      hint: "Which pair does FORWARD check: new reader on old data, or old reader on new data? The side that pair protects can wait."
      answer: producers
      explanation: >-
        FORWARD means data written with the new schema can be read with the previous
        one: an old reader skips a field it does not know. So producers can move first.
        A consumer on version 2 would fail on old records, which have no `provider` and
        no default to fill it from, so consumers move only after the old records no
        longer matter. FORWARD is BACKWARD's mirror image, and so is its upgrade order.
    - id: removal
      prompt: |
        `orders-value` is `BACKWARD`. Version 1 has `tenant` (a string, no default).
        Version 2 drops `tenant`. What happens?
      options:
        - {id: refused, label: "The registry refuses version 2 with HTTP 409"}
        - {id: oldbreak, label: "Accepted; consumers still on version 1 fail on new records"}
        - {id: newbreak, label: "Accepted; consumers on version 2 fail on old records"}
        - {id: fine, label: "Accepted; Avro skips missing fields, so nothing breaks"}
      hint: "BACKWARD checks one reader-writer pair. Which pair is it, and which pair does it leave unchecked?"
      answer: oldbreak
      explanation: >-
        BACKWARD only asks whether a version 2 reader can read version 1 data, and it
        can: it ignores the `tenant` the old records carry. Nobody asked whether a
        version 1 reader can read version 2 data. It cannot, because `tenant` is missing
        and version 1 has no default for it. On this lab's registry the removal is
        accepted. Under BACKWARD, deploy consumers first; under FULL this change is
        refused.
    - id: transitive
      prompt: |
        A subject has three versions:

        ```text
        v1: id
        v2: id, note (default "")
        v3: id, note (no default)
        ```

        Which compatibility level refuses version 3?
      options:
        - {id: backward, label: "`BACKWARD`"}
        - {id: transitive, label: "`BACKWARD_TRANSITIVE`"}
        - {id: forward, label: "`FORWARD`"}
        - {id: none, label: "None of these; all three accept it"}
      hint: "For each level, list the pairs of versions it compares, then check v3 against each."
      answer: transitive
      explanation: >-
        BACKWARD compares v3 with v2 only: v2 records carry `note`, so a v3 reader is
        fine. FORWARD asks whether v2 can read v3 data, and it can. Only the transitive
        check compares v3 with v1 as well, and v1 records have no `note` for a reader
        without a default. On this lab, BACKWARD accepted v3 and BACKWARD_TRANSITIVE
        refused it. If consumers replay a topic from the beginning, the transitive
        levels are the ones that protect them.
    - id: full
      prompt: Under `FULL`, which of these changes to `orders-value` does the registry accept?
      options:
        - {id: adddefault, label: "Adding `currency` with `\"default\": \"EUR\"`"}
        - {id: addplain, label: "Adding `currency` with no default"}
        - {id: removeplain, label: "Removing `tenant`, which has no default"}
        - {id: retype, label: "Changing `amount_cents` from `int` to `string`"}
      hint: "FULL checks both pairs. For each change, try the new reader on old data and the old reader on new data."
      answer: adddefault
      explanation: >-
        FULL is BACKWARD and FORWARD together: new readers read old data and old
        readers read new data. A field with a default passes both ways: new readers
        fill it in, old readers skip it. A field without a default fails BACKWARD, a
        removed field without a default fails FORWARD, and `int` to `string` fails both.
        Under FULL the two sides can deploy in either order.
    - id: where
      prompt: A producer with `auto.register.schemas` on writes its first record with a new schema. Where is compatibility checked?
      options:
        - {id: registry, label: In the registry, when the serializer registers the schema}
        - {id: client, label: In the producer client, against the schema it cached}
        - {id: broker, label: In the broker, when the record is appended to the topic}
        - {id: consumer, label: In each consumer, when it decodes the record}
      hint: "Which component in the path ever parses the schema id and the schema?"
      answer: registry
      explanation: >-
        The broker never looks at the bytes. The serializer registers the schema under
        the subject its strategy names, and the registry runs the check there, which is
        why the error arrives as a `SchemaRegistryError` from the serializer call.
        Anything that writes to the topic without going through that subject, a
        different subject name or plain bytes, is never checked at all.
---

A compatibility level is a promise about two programs that run with different
versions of one schema at the same time, which is what every rolling deploy is. The
registry checks each new version of a subject against the level before accepting it:
`BACKWARD` and `FORWARD` compare it with the previous version, the `_TRANSITIVE`
variants with every earlier version, `FULL` both ways, and `NONE` not at all.

Two rules of Avro schema resolution decide almost every answer. A reader skips any
field the writer had and the reader's schema does not. A field the reader's schema
has and the writer's did not is filled from the reader's `default`, and without a
default the record cannot be read. Work out each question from both sides: what an
upgraded reader meets in old records, and what a reader that has not upgraded meets
in new ones.

The registry client can ask before you deploy:

```python
registry.get_compatibility("run-<id>.orders-value")
registry.test_compatibility("run-<id>.orders-value", Schema(new_text, "AVRO"))
```

## Try it

Answer the questions. For each one, write down the two reader-writer pairs that the
level checks before you pick.

### What to look for

Every answer follows from the two resolution rules and from which pair the level
compares. If an explanation surprises you, redo that question from the old reader's
side.
