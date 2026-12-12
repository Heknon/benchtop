---
title: Authorization errors
summary: probe
kind: task
stage: failure
minutes: 8
concepts: [authorization]
kafka:
  topics:
    - {name: invoices, partitions: 3}
  groups: [billing]
runtime: {timeout: 90}
checks:
  - {id: clean, type: exit, title: exits}
---
Body.
