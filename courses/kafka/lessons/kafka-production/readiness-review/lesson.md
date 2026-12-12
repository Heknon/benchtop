---
title: A production readiness review
summary: Five client configurations from the order platform, and for each, the finding a reviewer should raise before it goes live.
kind: quiz
stage: judgment
minutes: 8
concepts: [client-security, idempotence, offset-commits, poll-liveness]
assumes: [The poll loop]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/producer/ProducerConfig.java#ENABLE_IDEMPOTENCE_CONFIG
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/consumer/ConsumerConfig.java#MAX_POLL_INTERVAL_MS_CONFIG
quiz:
  questions:
    - id: acks
      prompt: "The Java payments producer sets `acks=1` \"for latency\" and leaves everything else at its default, retries included. What should the review say?"
      options:
        - {id: a, label: "Fine: Java producers are idempotent by default, so retries cannot duplicate"}
        - {id: b, label: "Fine, if `retries=0` is added so that nothing is ever sent twice"}
        - {id: c, label: "Use acks=all: acks=1 quietly turns idempotence off, so retries can duplicate"}
        - {id: d, label: "Use acks=0: payments need the lowest latency the producer offers"}
      answer: c
      explanation: "Idempotence is on by default only if no conflicting setting is present. It needs `acks=all`; with `acks=1` and idempotence not set explicitly, the producer turns it off without an error, and a retry after a lost response writes the payment twice. A leader that fails before followers copy the record can also lose it. `retries=0` trades duplicates for lost records."
      hint: Read when `enable.idempotence` defaults to true, and what turns it off.
    - id: python
      prompt: "The Python order service (confluent-kafka) sets `acks=all` and says nothing about idempotence. Its author cites the Java docs: \"idempotence is on by default\". Is it?"
      options:
        - {id: a, label: "Yes: every client follows the Java producer's defaults"}
        - {id: b, label: "No: librdkafka's default is off, so it must be set explicitly"}
        - {id: c, label: "Yes, because `acks=all` turns idempotence on in every client"}
        - {id: d, label: "No: the Python client cannot be idempotent at all"}
      answer: b
      explanation: "confluent-kafka wraps librdkafka, which has its own defaults: `enable.idempotence` is false. A producer from the lab's client 2.16.2 with no setting reports no idempotent producer id in its statistics; with `enable.idempotence: True` it gets one. Defaults are per client library, so a review checks the setting where the code runs."
    - id: poll
      prompt: "The Java ledger consumer calls a bank API per record, with a 30 s timeout. It keeps `max.poll.records=500` and `max.poll.interval.ms=300000`. What is the main risk?"
      options:
        - {id: a, label: "None: heartbeats come from a background thread, so a slow loop is fine"}
        - {id: b, label: "Fetches get too large; `fetch.max.bytes` should be lowered first"}
        - {id: c, label: "The session times out; `session.timeout.ms` should be raised to 30 s"}
        - {id: d, label: "A slow batch outlasts 5 minutes, the member is removed and work repeats"}
      answer: d
      explanation: "Heartbeats keep the session alive, but `max.poll.interval.ms` bounds the time between poll() calls: past it, the member leaves the group and its partitions go to another member, which re-processes everything not yet committed. 500 records at up to 30 s each can take hours. Fewer records per poll (or a shorter API timeout) keeps the worst batch well under the interval."
    - id: commits
      prompt: "The notifications consumer has `enable.auto.commit=true`. Its poll loop hands each record to a thread pool and polls again at once. What should the review say?"
      options:
        - {id: a, label: "Auto-commit can commit records still in the pool; a crash loses them"}
        - {id: b, label: "Fine: auto-commit waits until each callback returns before committing"}
        - {id: c, label: "Fine: the thread pool makes processing faster and changes nothing else"}
        - {id: d, label: "Auto-commit commits every record twice when a thread pool is used"}
      answer: a
      explanation: "Auto-commit commits the positions poll() has returned, on a timer. Once records are handed to other threads, the next commits can cover records not yet sent; if the process dies then, those notifications are never sent. Commit manually, per partition, up to the highest offset whose record and all earlier ones are done."
    - id: tls
      prompt: "A consumer uses SASL_SSL with `ssl.endpoint.identification.algorithm` set to empty, \"because the certificate names did not match in staging\". What should the review say?"
      options:
        - {id: a, label: "Fine: the traffic is still encrypted, which is all TLS is for"}
        - {id: b, label: "Block it: any server with a CA-signed cert could pose as a broker"}
        - {id: c, label: "Fine: SASL authenticates the broker, so TLS hostname checks add nothing"}
        - {id: d, label: "Block it: SASL_SSL needs `sasl.mechanism=GSSAPI` for hostname checks"}
      answer: b
      explanation: "Encryption without verifying who is on the other end protects against eavesdropping but not against a man in the middle: any server with a certificate from a trusted CA is accepted as the broker, and the client then hands it its SASL password. SASL authenticates the client to the broker, not the other way round. The fix is certificates whose names match the advertised listeners."
---

A readiness review reads a service's client configuration before it takes traffic. Most
findings are not crashes; they are defaults that hold in a demo and fail on the first
broker restart, slow dependency or crash.

The questions follow four checks a reviewer runs on every client:

- **Duplicates and loss.** Is the producer idempotent with `acks=all`, in *this* client
  library? Defaults differ between the Java client and librdkafka.
- **Liveness.** Can the work done between two `poll()` calls ever exceed
  `max.poll.interval.ms`? If so, the group removes the member and the work repeats.
- **Commits.** Is an offset committed only after its record is fully handled?
- **Security.** Does the client verify the broker it talks to, not only encrypt?

## Common traps

- Reading one client's documentation and applying its defaults to another.
- Raising timeouts to hide a slow loop instead of bounding the work per poll.

## Try it

Review the five configurations and pick the finding you would raise for each.

### What to look for

For each setting, ask what happens on the first retry, slow call, crash or impostor.
