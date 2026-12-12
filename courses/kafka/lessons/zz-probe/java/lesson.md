---
title: Java probe
summary: A Java producer writes ten keyed records.
kind: code
stage: happy
minutes: 5
concepts: [log-model]
kafka:
  topics:
    - {name: events, partitions: 3}
runtime: {language: java, timeout: 60}
checks:
  - {id: written, type: records, title: ten records, topic: events, count: 10, partitioner: murmur2}
  - {id: clean, type: exit, title: exits}
---
Body.
