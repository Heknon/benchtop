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
hints:
  - Three settings change together: the address, the protocol and what the client trusts. Which listener address does the lab give you for TLS?
  - "`SASL_SSL` means TLS on the connection and a SASL login inside it. The login part you already have."
  - If the log says `certificate verify failed`, the client does not trust the broker's certificate authority yet. Which file in your working directory holds it?
checks:
  - id: tls
    type: output
    title: The client talked to the TLS listener
    regex: "connected to \\S+:(9094|1929\\d)"
    fail: "The metadata your client printed lists the plaintext SASL listener, not the TLS one (see the `connected to` line)."
    pass: "The brokers your client reached are on the TLS listener."
  - id: written
    type: records
    title: "`audit-events` holds the ten records"
    topic: audit-events
    count: 10
    pass: "`audit-events` holds 10 records written over SASL_SSL."
  - id: read
    type: records
    title: The consumer printed every record on the topic
    topic: audit-events
    in_output: true
    pass: "All 10 records were read back over SASL_SSL."
  - id: clean
    type: exit
    title: The program exits cleanly
---

The security team turns off the plaintext listener next month. From then on, every client
of the audit service connects over TLS and logs in with its own user, and the audit
service's config has neither.

## Two layers: TLS and SASL

Two things protect a connection to Kafka:

- **TLS** encrypts the connection and proves the broker's identity. The broker presents a
  certificate signed by a **certificate authority (CA)**; the client checks the signature
  against the CA certificates it trusts. The lab signs its brokers with its own CA, which
  every run gets as `ca.pem`.
- **SASL** proves the client's identity. With **SCRAM-SHA-512**, the client proves it
  knows the password without sending it. Your run's user is in `KAFKA_USERNAME` and
  `KAFKA_PASSWORD`.

`security.protocol` picks the combination: `SASL_PLAINTEXT` (login, no encryption, what
the runs so far have used), `SASL_SSL` (both), `SSL` (TLS only, with certificates as
identity). Each listener on a broker accepts one, on its own port:

```text
client --SASL_PLAINTEXT--> broker port 1909x (runs so far)
client --SASL_SSL--------> broker port 1929x (KAFKA_SSL_BOOTSTRAP)
```

The settings, with this lab's names:

```python
secure = {
    "bootstrap.servers": os.environ["KAFKA_SSL_BOOTSTRAP"],
    "security.protocol": "SASL_SSL",
    "ssl.ca.location": "ca.pem",           # trust the lab's CA
    "sasl.mechanism": "SCRAM-SHA-512",
    "sasl.username": os.environ["KAFKA_USERNAME"],
    "sasl.password": os.environ["KAFKA_PASSWORD"],
}
```

Without `ssl.ca.location`, librdkafka trusts only the system's CA store, and the lab's
brokers are not in it. The log fills with lines like this, and nothing is delivered:

```text
sasl_ssl://localhost:19291/bootstrap: SSL handshake failed:
  error:0A000086:SSL routines::certificate verify failed
```

The broker's metadata names the brokers as the listener you connected to advertises them,
so `list_topics()` shows which listener you are on.

## Common traps

- Changing `security.protocol` but not the address, or the other way round. The client
  then speaks TLS to a plaintext port or plaintext to a TLS port, and waits.
- Turning off `enable.ssl.certificate.verification` to make the error go away. The
  connection is still encrypted, but to anyone who can answer on that address.
- Pointing `ssl.ca.location` at the broker's own certificate instead of the CA that
  signed it. It works until the broker's certificate is renewed.

## Try it

The starter writes ten audit events and reads them back over the plaintext SASL listener.
Move it to the TLS listener in `KAFKA_SSL_BOOTSTRAP`, trusting `ca.pem`, with the same
SCRAM user.

### What to look for

The `connected to` line lists the three brokers on the TLS ports (19291 to 19293 on this
lab), then `delivered 10 of 10` and `read 10 of 10`. The run took about 3 seconds here;
TLS adds a handshake per broker connection, not per record.
