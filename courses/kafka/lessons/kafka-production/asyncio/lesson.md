---
title: Kafka in an asyncio service
summary: Publish order events from an asyncio service with AIOProducer, awaiting each delivery without blocking the event loop for every other request.
kind: code
stage: options
minutes: 9
concepts: [async-python]
assumes: [Delivery reports, poll and flush]
sources:
  - target/confluent_kafka-2.16.2/src/confluent_kafka/aio/producer/_AIOProducer.py
kafka:
  topics:
    - {name: order-events, partitions: 3}
runtime: {timeout: 60}
hints:
  - "`Producer.flush()` is a blocking call. While it waits, what else can the event loop run?"
  - "`confluent_kafka.aio.AIOProducer` has async `produce()` and `flush()`. Read what `produce()` returns: is it the delivered message?"
  - A delivery report reaches its future only when something calls `poll()`. Who polls in your program, and when?
checks:
  - id: delivered
    type: records
    title: "`order-events` holds all 300 orders, once each"
    topic: order-events
    count: 300
    unique: order_id
    pass: "All 300 order events are on `order-events`, none twice."
  - id: confirmed
    type: output
    title: Every request was answered after its delivery
    regex: "delivered 300 of 300"
    fail: "The program did not report 300 of 300 deliveries confirmed."
    pass: "300 of 300 requests saw their delivery confirmed."
  - id: lag
    type: output
    title: The event loop never stalls for more than 25 ms
    number: {regex: "event-loop lag: p50 [\\d.]+ ms, max ([\\d.]+) ms", value: {lt: 25}}
    hint: "That is the event loop's worst stall in ms: something holds the loop while publishing."
    pass: "The loop's worst stall stayed under 25 ms."
  - id: answered
    type: output
    title: Half the requests are answered within 50 ms
    number: {regex: "request time: p50 ([\\d.]+) ms", value: {lt: 50}}
    hint: "That is the median request time in ms: records sit in a batch, or their delivery reports are not being served."
    pass: "The median request was answered within 50 ms of arriving."
---

The order API is an `asyncio` web service. Every incoming HTTP request publishes an order
event to Kafka and returns `201` only after the broker confirms delivery, using
`producer.flush()`. Under moderate traffic, latency climbs across *every* endpoint — even
a simple `/healthz` check — while CPU utilization stays nearly idle.

## Why blocking calls stall an asyncio service

An `asyncio` service multiplexes all concurrent requests onto a **single event-loop
thread**. Tasks cooperate by yielding control whenever they hit an `await`.

A synchronous C call like `Producer.flush()` does not yield: it blocks the entire OS
thread until Kafka responds. While one request waits for its network round trip, every
other coroutine — other API requests, timers, and health checks — freezes in place:

```text
Event loop thread (blocking Producer.flush):
  req 1: produce -> [==== flush() BLOCKS LOOP ====] -> reply
  req 2:            [... frozen waiting ...]        -> produce
  /healthz:         [... frozen waiting ...]        -> reply
```

The extra time a scheduled task waits past its intended wake-up is **event-loop lag**.
The starter measures it by repeatedly running `asyncio.sleep(0.01)` and recording how
late each wake-up actually arrives.

## Offloading to AIOProducer

`confluent_kafka.aio.AIOProducer` wraps librdkafka for `asyncio`. Its async methods
offload blocking C calls onto a background thread pool so the event loop stays free to
serve other requests:

```text
Event loop thread              Worker thread pool
  req 1: await produce()  --->   enqueue in librdkafka
  /healthz: runs now!            broker ack arrives
  req 1: await delivery   <---   resolves Future
  req 1: replies 201
```

Publishing and confirming a single record takes **two `await`s**:

```python
producer = AIOProducer(
    kafkalab.client_config(linger_ms=5),
    batch_size=1,
    buffer_timeout=0.05,
)

delivery = await producer.produce(
    TOPIC, key=order["order_id"], value=json.dumps(order)
)
msg = await delivery   # resolves to delivered Message, or raises on error
```

1. `await producer.produce(...)` queues the record into `AIOProducer`'s internal batch
   buffer (flushing it to librdkafka once it reaches `batch_size` records or
   `buffer_timeout` seconds) and returns an `asyncio.Future`.
2. `await delivery` suspends *only this coroutine* until librdkafka invokes the delivery
   callback for this specific record, returning the delivered `Message` or raising a
   `KafkaException`.

At shutdown, call `await producer.flush()` and `await producer.close()` to drain any
remaining buffered records cleanly. (Note: headers are not supported in `AIOProducer`'s
batch mode; passing `headers=...` raises `NotImplementedError`.)

## Serving delivery callbacks promptly

A delivery future only resolves when librdkafka runs its delivery callback — and
librdkafka only runs callbacks inside `poll()` or `flush()`.

`AIOProducer` calls `poll(0)` immediately after handing a batch to librdkafka, which is
too early for that batch's own broker acknowledgments to have returned. Without an active
poller, a waiting request will not learn its record was delivered until either the *next*
batch is flushed or `AIOProducer`'s idle timer fires.

Running a small background coroutine that calls `await producer.poll(0.05)` keeps
delivery reports flowing as soon as brokers reply — and because `poll()` runs on the
worker thread pool, it never blocks the event loop:

```python
async def serve_deliveries(producer: AIOProducer, stop: asyncio.Event) -> None:
    while not stop.is_set():
        await producer.poll(0.05)
```

Tuning `batch_size` and `buffer_timeout` alongside that poller makes a dramatic
difference for request-response APIs:

```text
Configuration (300 requests over 3 s)         median req time
-------------------------------------------------------------
defaults (batch_size=1000, timeout=1 s)              ~3980 ms
batch_size=50, buffer_timeout=0.05                    ~720 ms
batch_size=1, no poller                                ~11 ms
batch_size=1, background poller task                    ~8 ms
```

A service that waits for each request's write before replying wants `batch_size=1` so
`AIOProducer` hands records to librdkafka immediately; librdkafka's own `linger.ms` still
groups concurrent records into efficient network batches on the wire.

> [!WARNING]
> Do not replace `await delivery` with `await producer.flush()` on every HTTP request.
> Although `await producer.flush()` avoids blocking the event loop, it forces each
> request to wait for *every other concurrent request's* queued records to finish
> draining, causing tail latency to climb as traffic grows.

## Common traps

- **Calling synchronous `Producer.flush()` inside an `async def`.** The code runs and
  delivers records, so tests pass — while in production it stalls the entire event loop
  for tens to hundreds of milliseconds on every publish.
- **Leaving `AIOProducer` at its default `batch_size=1000` and `buffer_timeout=1.0`.**
  Low-to-medium traffic APIs end up sitting in `AIOProducer`'s Python buffer for a full
  second before librdkafka even sees the record.
- **Awaiting only `await producer.produce(...)` and ignoring the returned `Future`.** That
  returns as soon as the record is queued locally, answering the HTTP client before Kafka
  has acknowledged anything.
- **Forgetting to cancel or stop the background poller before closing.** Always signal
  your `stop` event, await the poller task, and then call `await producer.flush()` and
  `await producer.close()`.

## Try it

The starter simulates 300 HTTP requests arriving over 3 seconds, each publishing with a
synchronous `Producer` and calling `flush()`. Replace it with `AIOProducer`, await each
order's own delivery future, add a background poller task so delivery callbacks resolve
promptly, and preserve the three summary output lines (`delivered`, `request time`, and
`event-loop lag`).

### What to look for

`delivered 300 of 300`, a median request time well under 50 ms (typically ~8–15 ms), and
a worst-case `event-loop lag` well under 25 ms (typically ~1–5 ms). Compare that against
the starter, which stalls the event loop for 50–220 ms whenever `flush()` blocks.
