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
    fail: "No `connected to` line names a broker on the TLS listener; the client reached the plaintext SASL listener or no broker at all (see the output)."
    pass: "The brokers your client reached are on the TLS listener."
  - id: written
    type: records
    title: "`audit-events` holds the ten records"
    topic: audit-events
    count: 10
    pass: "`audit-events` holds the 10 records."
  - id: read
    type: records
    title: The consumer printed every record on the topic
    topic: audit-events
    in_output: true
    pass: "All 10 records were read back."
  - id: clean
    type: exit
    title: The program exits cleanly
---

The security team is shutting off the plaintext listener next month. Until then, the
audit service still connects over `SASL_PLAINTEXT`, which means every audit event and
handshake crosses the network unencrypted and any host able to intercept traffic can
impersonate a broker. Moving the service means switching its client config to TLS and
verifying the broker's certificate without breaking SCRAM authentication.

## Two layers: TLS and SASL

Securing a Kafka client connection solves two separate problems, handled by two stacked
layers on the same TCP socket:

```text
+----------------------------------------------------------+
| TCP socket to broker TLS port (e.g. 19291)               |
|  +----------------------------------------------------+  |
|  | TLS layer: encrypts bytes + verifies broker via CA |  |
|  |  +----------------------------------------------+  |  |
|  |  | SASL layer: proves client user via SCRAM     |  |  |
|  |  |  +----------------------------------------+  |  |  |
|  |  |  | Kafka requests (Produce, Fetch, etc.)  |  |  |  |
|  |  |  +----------------------------------------+  |  |  |
|  |  +----------------------------------------------+  |  |
|  +----------------------------------------------------+  |
+----------------------------------------------------------+
```

- **TLS** encrypts all traffic on the wire and proves the *broker's* identity. During the
  handshake, the broker presents a certificate signed by a **certificate authority (CA)**.
  The client checks that signature against the CA certificates it trusts. Public websites
  use CAs already installed in your operating system; internal Kafka clusters almost
  always use a private CA. This lab generates its own CA and places the certificate at
  `ca.pem` in your working directory.
- **SASL** proves the *client's* identity once the tunnel is open. With **SCRAM-SHA-512**,
  the client and broker run a salted challenge-response exchange, so the raw password
  never travels over the wire. Your run's credentials live in `KAFKA_USERNAME` and
  `KAFKA_PASSWORD`.

`security.protocol` chooses which layers are active:

- `PLAINTEXT` — neither encryption nor authentication.
- `SASL_PLAINTEXT` — SASL login over an unencrypted socket (what earlier runs used).
- `SSL` — TLS encryption, with optional client certificates (mTLS) for identity.
- `SASL_SSL` — TLS encryption plus a SASL login inside the tunnel.

A broker exposes each protocol on its own **listener** and port:

```text
client --SASL_PLAINTEXT--> port 1909x (KAFKA_BOOTSTRAP)
client --SASL_SSL--------> port 1929x (KAFKA_SSL_BOOTSTRAP)
```

## Configuring the client

Switching from plaintext SASL to `SASL_SSL` changes three things together: the bootstrap
address, the security protocol, and the CA file the client trusts:

```python
secure = {
    "bootstrap.servers": os.environ["KAFKA_SSL_BOOTSTRAP"],
    "security.protocol": "SASL_SSL",
    "ssl.ca.location": "ca.pem",          # trust the lab's private CA
    "sasl.mechanism": "SCRAM-SHA-512",    # challenge-response login
    "sasl.username": os.environ["KAFKA_USERNAME"],
    "sasl.password": os.environ["KAFKA_PASSWORD"],
}
```

- `bootstrap.servers` points at the TLS listener so the initial TCP socket lands on a port
  expecting a TLS handshake.
- `security.protocol` tells librdkafka to wrap the socket in TLS first and run SASL
  inside it.
- `ssl.ca.location` tells librdkafka which CA bundle to trust when checking the broker's
  certificate. Without it, librdkafka falls back to the OS trust store, which does not
  know about the lab's private CA. Every connection then fails during the TLS handshake
  and no records leave the client:

```text
sasl_ssl://localhost:19291/bootstrap: SSL handshake failed:
  error:0A000086:SSL routines::certificate verify failed
```

> [!NOTE]
> Brokers return metadata using the **advertised listener** matching the port you
> connected to. When you bootstrap onto `KAFKA_SSL_BOOTSTRAP`, `list_topics()` returns
> every broker's TLS port (19291–19293 in this lab), and all subsequent partition leader
> connections stay on TLS automatically.

## Common traps

- **Changing `security.protocol` without changing `bootstrap.servers` (or vice versa).**
  The client then sends TLS `ClientHello` bytes to a plaintext port, or plaintext Kafka
  frames to a TLS port. Neither side understands the other, so the broker closes the
  socket and the client retries silently until its timeout expires.
- **Disabling `enable.ssl.certificate.verification` to silence a CA error.** Traffic is
  still encrypted, but the client stops checking who holds the other end of the tunnel,
  leaving the connection open to man-in-the-middle interception.
- **Pointing `ssl.ca.location` at a single broker's leaf certificate instead of the CA.**
  It appears to work on day one, then breaks the entire fleet as soon as broker
  certificates rotate, because the new leaf certificate no longer matches the pinned file.

## Try it

The starter writes ten audit events and reads them back using `kafkalab.client_config()`,
which points at the plaintext SASL listener. Replace that config so both the producer and
the consumer connect to `KAFKA_SSL_BOOTSTRAP` over `SASL_SSL`, trust `ca.pem`, and
authenticate with `KAFKA_USERNAME` and `KAFKA_PASSWORD` using `SCRAM-SHA-512`.

### What to look for

The `connected to` line lists all three brokers on their TLS ports (`19291` through
`19293`), followed by `delivered 10 of 10` and `read 10 of 10`. Notice that the whole run
still finishes in a few seconds: TLS performs one handshake per broker connection, not per
record.
