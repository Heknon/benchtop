---
title: Registry seed probe
summary: A topic seeded with Avro records through the registry.
kind: code
stage: core
minutes: 5
concepts: [schemas]
kafka:
  registry: true
  topics:
    - {name: orders, partitions: 1, seed: {count: 5, format: registry, schema: order.avsc, key: "o-{i}", value: '{{"id": "o-{i}", "amount": {i}}}'}}
runtime: {timeout: 30}
checks:
  - {id: out, type: output, title: decoded five, contains: "decoded 5"}
---
Body.
