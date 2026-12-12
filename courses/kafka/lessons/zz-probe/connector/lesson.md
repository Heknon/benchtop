---
title: Connector probe
summary: A FileStreamSink writes the topic to a file.
kind: config
stage: happy
minutes: 5
concepts: [connect-basics]
kafka:
  connector: to-file
  topics:
    - {name: lines, partitions: 1, seed: {count: 5, value: "line {i}"}}
runtime: {timeout: 40}
checks:
  - {id: state, type: connector, title: running, state: RUNNING}
  - {id: out, type: file, title: five lines, file: out.txt, lines: 5, wait_s: 20}
---
Body.
