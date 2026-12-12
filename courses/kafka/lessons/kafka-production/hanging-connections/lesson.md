---
title: A client that hangs on connect
summary: Diagnose a producer that never delivers and never fails because its security protocol does not match the listener, and fix it.
kind: code
stage: failure
minutes: 7
concepts: [client-security]
assumes: [Connecting with TLS and SASL]
sources:
  - target/kafka-4.3.2-src/clients/src/main/java/org/apache/kafka/clients/CommonClientConfigs.java#SECURITY_PROTOCOL_CONFIG
kafka:
  tls: true
  topics:
    - {name: audit-events, partitions: 3}
runtime: {timeout: 40}
hints:
  - Run it and read the lines librdkafka writes to stderr. In which state does each connection end?
  - "`APIVERSION_QUERY` is the first request a client sends. A broker that closes the connection before answering it did not understand what it received."
  - Compare the protocol this client speaks with the one the listener at `KAFKA_SSL_BOOTSTRAP` expects.
checks:
  - id: tls
    type: output
    title: The client is on the TLS listener
    regex: "connected to \\S+:(9094|1929\\d)"
    fail: "No `connected to` line names a broker on the TLS listener: the client got no metadata, or it went back to the plaintext listener (see the output)."
    pass: "The client fetched metadata from the TLS listener."
  - id: delivered
    type: records
    title: "`audit-events` holds the five records"
    topic: audit-events
    count: 5
    pass: "All 5 records reached `audit-events`."
  - id: in-time
    type: exit
    title: The program exits 0 within 25 seconds
    code: 0
    within_s: 25
    pass: "The program delivered everything and exited 0 well inside 25 s."
---

The audit service was moved to the TLS listener with a one-line change: the bootstrap
address. Its deploy went green, and then nothing happened. No exception, no error in the
service's log, and no audit events. The process sat in `flush()` until someone restarted it.

## Why it waits instead of failing

A client does not fail when a broker is unreachable: it reconnects in the background and
keeps records queued, because brokers do restart. Delivery fails only when a record's
`delivery.timeout.ms` (300 s by default) expires, and `flush()` with no timeout waits for
exactly that. A connection that can never work looks the same to the client as a broker
that is slow to come back.

Here the address points at a TLS listener, but `security.protocol` still says
`SASL_PLAINTEXT`. The client sends its first request, `ApiVersions`, as plain bytes; the
broker expects a TLS handshake, cannot parse them, and closes the connection. librdkafka
logs it at level 6 (informational) and tries again:

```text
sasl_plaintext://localhost:19291/bootstrap: Disconnected:
  connection closed by peer: receive 0 after POLLIN
  (after 1ms in state APIVERSION_QUERY)
```

Read the URL and the state. `sasl_plaintext://` is what the client speaks, and a
disconnect within a millisecond in `APIVERSION_QUERY`, before any login, means the two
ends disagree on the protocol, not on the password. A wrong password fails later, in the
SASL state, with an authentication error.

```python
conf = {
    "bootstrap.servers": os.environ["KAFKA_SSL_BOOTSTRAP"],
    "security.protocol": "SASL_SSL",   # what the listener expects
    "ssl.ca.location": "ca.pem",
    ...
}
```

## Common traps

- Treating level-6 `FAIL` lines as noise. They are the only sign of this problem.
- Calling `flush()` with no timeout in a service. It waits as long as delivery can take,
  and with the default that is five minutes per record.
- Raising timeouts. The connection cannot succeed, so a longer wait only delays the
  failure.

## Try it

The starter's connection settings point at the TLS listener but speak plaintext SASL. It
uses a 15 s `delivery.timeout.ms`, so it fails after about 26 s (10 s waiting for metadata, then 16 s for deliveries) with `delivered 0 of 5`
and `_MSG_TIMED_OUT` instead of hanging. Moving it back to the plaintext listener is not the fix: the security team is turning that off. Read its log and fix the connection.

### What to look for

A `connected to` line with the TLS ports, no `Disconnected` lines, `delivered 5 of 5`, and an exit within a few seconds: the fixed
client finished in about 3 seconds here.
