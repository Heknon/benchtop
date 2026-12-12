---
title: Outage probe
summary: Writes survive a six-second outage.
kind: code
stage: failure
minutes: 5
concepts: [delivery-timeout]
kafka:
  topics:
    - {name: events, partitions: 1}
  during:
    - {at_s: 3, quota: {producer_byte_rate: 200, say: "the broker starts throttling you"}}
    - {at_s: 10, quota: null}
runtime: {timeout: 60}
checks:
  - {id: all, type: records, title: all 30, topic: events, sequence: value.seq, from: 0, to: 29}
---
Body.
