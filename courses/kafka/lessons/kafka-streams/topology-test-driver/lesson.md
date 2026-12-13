---
title: Testing with TopologyTestDriver
summary: Reproduce a production crash in a unit test without a cluster, fix it, and write tests that would catch the next bug.
kind: code
stage: happy
minutes: 8
concepts: [streams-testing]
assumes: [Your first topology]
sources:
  - target/kafka-4.3.2-src/streams/test-utils/src/main/java/org/apache/kafka/streams/TopologyTestDriver.java
kafka:
  topics:
    - name: cases
      partitions: 1
      seed:
        - count: 25
          key: "o-{i}"
          value:
            order_id: "o-{i}"
            status: "{['paid', 'paid', 'paid', 'created', 'refunded'][i % 5]}"
            amount_cents: "{[50000, 49999, 80000 + i, 90000, 60000][i % 5]}"
            expect: "{['review', 'skip', 'review', 'skip', 'skip'][i % 5]}"
        - count: 5
          key: "o-bad-{i}"
          value: "order o-bad-{i} amount=9000000"
    - {name: results, partitions: 1}
runtime: {language: java, timeout: 60}
hints:
  - Each test gets a fresh driver. Pipe in one or two records and look at what `out` holds afterwards.
  - "A good test pins a boundary: the smallest amount that must be reviewed, and the largest that must not."
  - The bad value from production is not JSON at all. What does `parse` return for it, and what does the next step do with that?
checks:
  - id: tests-pass
    type: output
    title: Your tests pass on your topology
    number: {regex: "^tests: (\\d+) passed, 0 failed", value: {gte: 4}}
    fail: "Your tests do not all pass on your topology, or there are fewer than four of them. The FAIL lines in the output say which."
    pass: "Your tests all pass on your topology."
  - id: mutants
    type: output
    title: Your tests catch both broken copies of the topology
    regex: "^mutants caught: 2 of 2"
    fail: "At least one broken copy of the topology passes every one of your tests (see `mutants caught` in the output)."
    pass: "Both broken copies fail at least one of your tests."
  - id: no-crash
    type: output
    title: The topology survives a value that is not JSON
    not_regex: "the topology threw"
    fail: "The topology threw on one of the lab's cases (see the output)."
    pass: "The topology skipped the five values that are not JSON."
  - id: cases
    type: compare
    title: The lab's cases go to review exactly when they should
    topic: cases
    where: {expect: review}
    field: order_id
    other: results
    fail: "The orders your topology sent to review are not the 10 the lab expects."
    pass: "Your topology sent exactly the 10 orders that need review."
  - id: clean
    type: exit
    title: The program exits cleanly
---

Your order-review topology watches incoming orders and routes paid orders of 500.00
(50,000 cents) or more to a manual review queue. Last night it crashed in production:
an upstream producer emitted a plain-text string instead of JSON, the stream thread
threw an uncaught exception, and the whole app transitioned to `ERROR` and stopped
processing.

Before you patch the code, you want a fast, repeatable unit test that reproduces the
exact crash and locks in the business rules. Spinning up a real Kafka broker, creating
topics, and waiting for consumer group rebalances on every test case would take tens
of seconds per test—too slow to run while iterating.

## Running a topology without a broker

`TopologyTestDriver` executes your real `Topology` object directly in-process, with no
network and no broker. Because your `topology(in, out)` method returns a plain
`Topology` independent of `KafkaStreams`, you can hand that exact graph to the driver:

```text
in.pipeInput(k, v) -> [ Your Topology ] -> out.readKeyValue()
  (synchronous)         (in-process)         (assert output)
```

```java
try (TopologyTestDriver d = new TopologyTestDriver(topology("in", "out"), props)) {
    TestInputTopic<String, String> in =
        d.createInputTopic("in", new StringSerializer(), new StringSerializer());
    TestOutputTopic<String, String> out =
        d.createOutputTopic("out", new StringDeserializer(), new StringDeserializer());

    in.pipeInput("o-1", "{\"order_id\":\"o-1\",\"status\":\"paid\",\"amount_cents\":80000}");
    KeyValue<String, String> kv = out.readKeyValue();
}
```

How the driver behaves:

- **`pipeInput(key, value)` is synchronous.** The record runs through every operator
  in your topology before `pipeInput` returns. If an operator throws—just like the
  production crash—that exception propagates straight out of `pipeInput` and fails
  your test immediately.
- **`TestOutputTopic` captures every emitted record.** Call `out.readKeyValue()` to
  pop the next output record, `out.readKeyValuesToList()` to drain all of them, or
  `out.isEmpty()` to assert that nothing was emitted.
- **No external infrastructure, full fidelity.** In later lessons, the same driver
  also lets you inspect local state stores (`getKeyValueStore`) and pass explicit
  event timestamps to test windows deterministically.

> [!TIP]
> Keep `topology(inTopic, outTopic)` as a pure static factory method separate from
> `main` and `KafkaStreams`. That separation is what makes unit testing a topology
> effortless.

## How the lab's test harness works

The starter's `main` runs three phases automatically:

1. **Your tests on your topology.** Each entry in `tests()` runs against a brand-new
   `TopologyTestDriver` and prints `ok` or `FAIL`.
2. **Mutation checks.** The harness runs your same test suite against two deliberately
   broken copies of the topology (mutants)—one with a wrong threshold comparison and
   one that forgets to check `status`. A strong test suite must fail on both mutants;
   if all your tests still pass on a broken topology, your tests have a blind spot.
3. **Lab verification cases.** Finally, the harness reads 30 hidden records from
   `cases`, pipes them through your topology, and writes the outputs to `results`.

## Common traps

- **Piping records without asserting anything.** If a test only calls `pipeInput` and
  never checks `out.isEmpty()` or `out.readKeyValue()`, it passes even when the
  topology drops valid orders or forwards bad ones—so mutants slip right past it.
- **Testing only easy values far from the boundary.** An 80,000-cent order passes both
  `>= 50_000` and `> 50_000`. Testing `50_000` (must go to review) and `49_999` (must
  not) is what actually pins the threshold.
- **Fixing the bug before seeing a failing test.** If you patch `topology()` first,
  you never prove that your test actually catches the crash. Reproduce the failure
  first, then fix it.

## Try it

Add tests in `tests()` covering:
- the exact 500.00 (`50_000` cents) boundary (both at and just below),
- an order that is not `paid` even with a high amount,
- a malformed value that is not JSON at all.

Run the program once: your not-JSON test should fail with the `NullPointerException`
from production. Then update `topology()` so unparseable records are skipped cleanly,
and run again.

### What to look for

Every test prints `ok`, `mutants caught: 2 of 2`, no `the topology threw` lines, and
a `cases:` summary showing how many of the 30 lab records went to review. The entire
test suite runs in well under a second; nearly all the elapsed time is JVM startup.

