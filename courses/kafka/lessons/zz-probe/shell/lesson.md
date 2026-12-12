---
title: Shell probe
summary: Use the CLI to describe a topic and read it.
kind: task
stage: happy
minutes: 5
concepts: [cli-tools]
kafka:
  topics:
    - {name: seeded, partitions: 2, seed: {count: 5, key: "k{i}", value: "v{i}"}}
runtime: {timeout: 60}
checks:
  - {id: seen, type: output, title: printed the five values, regex: "v4"}
  - {id: clean, type: exit, title: exits}
---
Body.
