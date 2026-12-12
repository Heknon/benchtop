---
title: Crash probe
summary: Two instances in one group; instance 1 is killed and restarts.
kind: code
stage: failure
minutes: 5
concepts: [consumer-groups]
kafka:
  topics:
    - {name: work, partitions: 4, seed: {count: 200, key: "k{i % 20}", value: '{{"n": {i}}}'}}
  groups: [workers]
  watch: [workers]
runtime: {timeout: 40, instances: 2, crash: {after_s: 6, instances: [1]}}
checks:
  - {id: all, type: sink, title: every record handled, count: ">=200", unique: n}
  - {id: rebal, type: group, title: the group rebalanced, group: workers, rebalances: ">=2"}
---
Body.
