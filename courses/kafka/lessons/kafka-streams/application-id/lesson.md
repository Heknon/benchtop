---
title: What application.id owns
summary: Four decisions about renaming, sharing, changing and resetting a Streams app, and what each does to its offsets and state.
kind: quiz
stage: options
minutes: 5
concepts: [streams-basics, ktable-state]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/src/main/java/org/apache/kafka/streams/StreamsConfig.java#APPLICATION_ID_CONFIG
quiz:
  questions:
    - id: rename
      prompt: "The order platform's `fulfilment` app has run for months. A cleanup renames its `application.id` to `fulfilment-v2` and deploys. The input topics and code are unchanged. What does the new deploy do?"
      options:
        - {id: a, label: "Joins a new, empty group, reads its inputs from the earliest offset and rebuilds its state into new internal topics"}
        - {id: b, label: "Carries on from the old group's committed offsets, because the input topics did not change"}
        - {id: c, label: "Copies the old offsets and changelogs to the new name on its first start, then carries on"}
        - {id: d, label: "Refuses to start because internal topics for this topology already exist under another name"}
      answer: a
      explanation: "The id is the group id, so a new id is a new group with no committed offsets; Streams' default `auto.offset.reset` is `earliest`, so it reprocesses everything. Its stores get new changelogs prefixed `fulfilment-v2-` and start empty. For `fulfilment` that means every past order joined again and shipped twice. The old group and topics stay behind until someone deletes them."
      hint: The id doubles as the consumer group id. What does a brand-new group have committed?
    - id: shared
      prompt: "A reporting job is copied from `fulfilment`, its topology changed, and deployed with the same `application.id` by mistake. Both apps now run. What happens?"
      options:
        - {id: a, label: "Each app reads every record, as two separate consumer groups on the same topics would"}
        - {id: b, label: "They join one group and split the tasks between them, so each sees only part of the input"}
        - {id: c, label: "The second app fails at once, because the broker allows one instance per application id"}
        - {id: d, label: "The broker adds the client id to the group name, so the two groups stay separate"}
      answer: b
      explanation: "Instances with one `application.id` are, by design, instances of one app: the group hands each some of the tasks. Two different topologies in one group give both apps half the data at best, and assignment errors when their subtopologies disagree. The id must be unique per application in the cluster, which is what the `APPLICATION_ID_CONFIG` doc string says."
      hint: How does Streams scale out to more instances?
    - id: renumber
      prompt: "An app counts items with `groupBy(...).count()` and no names. Its changelog is `run-7694ac6c7e.app-KSTREAM-AGGREGATE-STATE-STORE-0000000003-changelog`. You add a `filter` before `groupBy` and redeploy with the same id. What happens to the counts?"
      options:
        - {id: a, label: "They carry on: Streams matches the new store to the old one by its position in the topology"}
        - {id: b, label: "The app fails at startup with a TopologyException because the topology changed"}
        - {id: c, label: "They start again from zero: the generated store name shifts, so it is a new store"}
        - {id: d, label: "They double, because the old and new stores both count each record"}
      answer: c
      explanation: "Generated names number every processor in the topology, so one more step makes the store `...-0000000004` with a new changelog and repartition topic, starting empty, while committed offsets continue past the old data. Name what holds state: `Grouped.as(\"items\")`, `Materialized.as(\"item-counts\")`. Then the names survive edits to the topology."
      hint: Where does the number at the end of the store name come from?
    - id: reset
      prompt: "You need `fulfilment` to reprocess its inputs from the start, keeping the same `application.id`. Which is enough?"
      options:
        - {id: a, label: "Stop it, run kafka-streams-application-reset.sh for the id, and clean its local state before starting"}
        - {id: b, label: "Stop it, delete its consumer group, and start it again with the same state directory"}
        - {id: c, label: "Set auto.offset.reset to earliest and restart it, since that is where it then begins"}
        - {id: d, label: "Start it with a new state.dir, which rebuilds the stores and rewinds the offsets"}
      answer: a
      explanation: "The reset tool rewinds the input offsets and deletes the app's internal topics (repartition and changelog), and `KafkaStreams.cleanUp()` or deleting the state directory removes the local stores. Deleting only the group leaves the changelogs, so old state is restored and counted again. `auto.offset.reset` applies only when there is no committed offset, and a new state directory is restored from the old changelogs."
      hint: An app's position lives in three places. Which option clears all of them?
---

`application.id` looks like a label. It is the only thing that ties a running Streams
app to what it has done so far:

- the consumer group whose committed offsets say how far each input has been read;
- the prefix of every internal topic: repartition topics and the changelogs that back
  the state stores;
- the prefix of client ids and, with exactly-once, of transactional ids;
- the directory under `state.dir` where local stores live.

On this lab, a run with prefix `run-7694ac6c7e.` and `application.id`
`run-7694ac6c7e.app` that counts with `groupBy(...).count()` left these behind:

```text
group   run-7694ac6c7e.app
topics  run-7694ac6c7e.app-KSTREAM-AGGREGATE-STATE-STORE-0000000003-repartition
        run-7694ac6c7e.app-KSTREAM-AGGREGATE-STATE-STORE-0000000003-changelog
```

A store or repartition topic you do not name gets a generated name: the operation and
a number. The four questions below are decisions a team makes about a running app.
For each, think about which of these pieces it changes and which it leaves behind.
