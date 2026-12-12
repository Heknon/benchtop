---
title: Unit tests with the mock cluster
summary: Test the order service's publishing code against librdkafka's in-process mock cluster, and make the tests catch three broken copies of it.
kind: code
stage: happy
minutes: 8
concepts: [client-testing]
assumes: [Delivery reports, poll and flush]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/cimpl.pyi
runtime: {timeout: 120}
hints:
  - Each broken copy in `mutants.py` breaks one promise in `order_events.py`'s docstrings. Which promise does each break?
  - "`read_back` gives you real `Message` objects: `key()`, `value()` and `headers()` are what a consumer of the order events would see."
  - "To test the failure path you need deliveries to fail. The mock cluster takes settings like `test.mock.broker.rtt`; combine one with a short `message.timeout.ms`."
checks:
  - id: tests-pass
    type: output
    title: At least three tests, all passing on the real code
    number: {regex: "tests: (\\d+) passed, 0 failed", value: {gte: 3}}
    fail: "Your tests do not all pass on `order_events.py`, or there are fewer than three (see the FAIL lines)."
    pass: "Your tests pass on the reference code."
  - id: mutants
    type: output
    title: Every broken copy fails at least one test
    regex: "mutants caught: 3 of 3"
    fail: "At least one broken copy passes all your tests (see the `mutant ... NOT caught` lines)."
    pass: "All 3 broken copies are caught: keyed by tenant, a Python repr value, and ignored delivery failures."
  - id: no-cluster
    type: topic
    title: The tests did not touch the lab's cluster
    only: []
    fail: "The run created topics on the lab's cluster; unit tests should run against the mock cluster only."
    pass: "No topic was created on the real cluster: everything ran on the mock cluster."
---

The order service's `publish_all` once swallowed failed deliveries for a week: the code
returned normally, the HTTP handler answered 201, and the orders were never in Kafka. The
fix shipped with no test, because testing it seemed to need a cluster that could be made
to fail on demand.

## A cluster inside the client

librdkafka can start a **mock cluster** inside the client process: set
`test.mock.num.brokers` and the client ignores `bootstrap.servers`, starts that many fake
brokers on local ports, and talks to them over real sockets. Topics are created on first
use. The client logs it at startup:

```text
Mock cluster enabled: original bootstrap.servers and security.protocol
  ignored and replaced with 127.0.0.1:42161,127.0.0.1:33229,...
```

```python
p = Producer({"test.mock.num.brokers": 3})
order_events.publish(p, "orders", order)
p.flush(5)
```

A consumer reaches the same mock cluster through the broker addresses in the producer's
metadata (`p.list_topics().brokers`); the `read_back` helper does that. The mock brokers
also take fault settings, such as `test.mock.broker.rtt` (a delay in ms on every
request), so a test can make deliveries time out without touching a real cluster. Each
test gets a fresh cluster in a fraction of a second.

## Tests that catch something

A test that only checks "no exception" passes on almost any bug. Read back what a
consumer would see and assert each promise the code makes:

- the key (order id, so one order's events stay in order),
- the value (JSON that `json.loads` accepts) and the `schema` header,
- that `publish_all` raises when deliveries fail.

`mutants.py` holds three broken copies, each with one bug that has shipped in real
services. The harness at the bottom of `main.py` runs your tests on `order_events.py`,
where they must pass, and on each broken copy, where at least one must fail.

## Common traps

- Asserting only that `flush()` returned 0. It does on all three broken copies.
- Comparing the value with `str(order)`. A test written that way passes on the broken copy
  that writes a Python repr instead of JSON.
- Pointing tests at a real cluster "just for this one". They become slow, flaky and
  dependent on whatever else is on it.

## Try it

The starter has one test, which passes on everything. Add tests until all three broken
copies are caught, using `mock_producer()` and `read_back()`.

### What to look for

`tests: 4 passed, 0 failed` (or however many you write), then `caught` for each of the
three mutants. The reference solution's four tests, run over the reference
code and the three mutants, took about 43 seconds here; the timeout test is the slow one.
