---
title: Authorization errors
summary: Read the authorization errors a billing job gets, list what its user may touch, and fix the job to stay inside its prefixed ACLs.
kind: task
stage: failure
minutes: 8
concepts: [authorization]
assumes: [Connecting with TLS and SASL]
sources:
  - target/kafka_2.13-4.3.2/bin/kafka-acls.sh
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/common/protocol/Errors.java
kafka:
  topics:
    - {name: invoices, partitions: 3}
  groups: [billing]
runtime: {timeout: 90}
hints:
  - "Read the exception names: which resource does each one say you may not use?"
  - "`kafka-acls.sh --list --principal User:<you>` shows what this user is allowed. Compare the resource names there with the ones the job uses."
  - The consumer needs rights on two resources, the topic and the group. Fixing one shows the next error.
checks:
  - id: listed
    type: output
    title: The script listed this user's ACLs
    regex: "principal=User:run-[0-9a-f]+, host=\\*, operation=ALL, permissionType=ALLOW"
    fail: "The output has no ACL listing for this run's user. `kafka-acls.sh --list` with `--principal` prints one."
    pass: "The script listed the user's ACLs: ALL on resources under the run's prefix."
  - id: written
    type: records
    title: "`invoices` holds the five invoices"
    topic: invoices
    count: 5
    pass: "`invoices` holds the 5 invoices."
  - id: read
    type: records
    title: The consumer printed every invoice
    topic: invoices
    in_output: true
    pass: "The consumer printed all 5 invoices."
  - id: committed
    type: group
    title: "`billing` committed its offsets at the end of `invoices`"
    group: billing
    topic: invoices
    committed: end
  - id: no-denials
    type: output
    title: No step was refused
    stream: both
    not_regex: "AuthorizationException|AUTHORIZATION_FAILED"
    fail: "A step was still refused: the output shows an authorization error."
    pass: "No authorization error in the output."
---
Body.
