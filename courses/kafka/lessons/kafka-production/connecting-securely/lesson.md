---
title: Connecting with TLS and SASL
summary: Point a client at the lab's SASL_SSL listener, trust its certificate authority, log in with SCRAM, and write and read records.
kind: code
stage: happy
minutes: 8
concepts: [client-security]
assumes: [Your first records]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/SaslConfigs.java#SASL_MECHANISM
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/config/SslConfigs.java
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/CommonClientConfigs.java#SECURITY_PROTOCOL_CONFIG
kafka:
  tls: true
  topics:
    - {name: audit-events, partitions: 3}
  groups: [auditor]
runtime: {timeout: 60}
checks:
  - id: written
    type: records
    title: "`audit-events` holds the ten records"
    topic: audit-events
    count: 10
---
Body.
