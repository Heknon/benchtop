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

The review topology below sends paid orders of 500.00 or more to a review topic. Last
night it stopped in production: one upstream service wrote a value that was not JSON,
the stream thread died on it, and the app went to `ERROR`. Before you fix it, you want
a test that fails for the same reason. Starting a cluster, a producer and the app for
each case would take a minute per test.

## The driver

`TopologyTestDriver` runs a `Topology` inside your test, with no broker. You build the
topology as usual, hand it to the driver, and create test topics for its inputs and
outputs:

```java
try (TopologyTestDriver d = new TopologyTestDriver(topology("in", "out"), props)) {
    TestInputTopic<String, String> in = d.createInputTopic("in", new StringSerializer(), new StringSerializer());
    TestOutputTopic<String, String> out = d.createOutputTopic("out", new StringDeserializer(), new StringDeserializer());
    in.pipeInput("o-1", "{\"order_id\":\"o-1\",\"status\":\"paid\",\"amount_cents\":80000}");
    KeyValue<String, String> kv = out.readKeyValue();   // what the topology wrote
}
```

`pipeInput` processes the record synchronously, through every step, before it returns.
`readKeyValue()` takes the next output record, and `isEmpty()` says whether there is
none. If a step throws, the exception comes out of `pipeInput`, so a crash in
production is a failing test here. The driver also commits and punctuates when you
tell it to, and exposes state stores (`getKeyValueStore`), which later lessons use.

## The harness

The program's `main` is the lab's harness. It runs each entry of `tests()` on a fresh
driver and prints `ok` or `FAIL`. Then it runs your tests against two copies of the
topology that each have a bug, the kind a later edit could introduce. Tests that pass
on both copies would not have noticed that bug. Last, it pipes the lab's own cases,
which you do not see, through your topology and writes what comes out to `results`.

## Common traps

- A test that pipes records in and asserts nothing. It passes on every version of the
  topology, the broken copies included.
- Testing only the obvious case. 80,000 cents goes to review under almost any
  version; 50,000 and 49,999 tell a correct threshold from an off-by-one.
- Fixing the topology before you have a failing test. Then nothing shows the fix
  works, or keeps it working.

## Try it

Write tests in `tests()` for the threshold boundary, an order that is not paid, and a
value that is not JSON. Run it: the not-JSON test should fail with the
`NullPointerException` from production. Then fix the topology so such records are
skipped, and run again.

### What to look for

Every test `ok`, `mutants caught: 2 of 2`, and a `cases:` line that says how many of
the lab's 30 cases went to review. The tests themselves take well under a second; most
of the run is the JVM starting.
