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

The order API is an asyncio service. Each request publishes an order event and answers
only once Kafka has it, using `producer.flush()`. Under load, latency of every endpoint,
including the health check, climbs, though the CPU is mostly idle.

## One thread, one loop

An **asyncio** service runs every request on one thread, taking turns at each `await`. A
call that blocks without awaiting, such as `Producer.flush()`, holds the thread until it
returns, and every other request waits. The delay before a waiting task gets its turn is
the **event-loop lag**; the program measures it by timing how late a 10 ms
`asyncio.sleep` wakes up.

```text
request 1: produce, flush ......... (loop blocked) ... answer
request 2:          waiting         waiting         produce, flush ...
health check:       waiting         waiting         waiting
```

## AIOProducer

`confluent_kafka.aio.AIOProducer` wraps the producer for asyncio. Its methods are
coroutines; the blocking work runs on a thread pool, so the loop keeps serving other
requests. `produce()` collects records into a batch, hands the batch to librdkafka when
it holds `batch_size` records or has waited `buffer_timeout` seconds, and returns an
`asyncio.Future` for the record's delivery:

```python
producer = AIOProducer(kafkalab.client_config(linger_ms=5), batch_size=1, buffer_timeout=0.05)

delivery = await producer.produce(TOPIC, key=order["order_id"], value=json.dumps(order))
msg = await delivery   # the delivered message, or an exception if it failed
```

Two awaits: the first queues the record, the second waits for this record's delivery
report. `await producer.flush()` and `await producer.close()` at shutdown send whatever is
still buffered. Headers are not supported in its batch mode: `produce()` raises
`NotImplementedError` if you pass them.

## Who serves the delivery reports

The future resolves inside a delivery callback, and librdkafka runs callbacks only from
`poll()` or `flush()`. AIOProducer calls `poll(0)` once, right after it hands a batch
over: too early for that batch's own acks. Otherwise a request learns its fate when the
*next* batch goes out, or when AIOProducer's idle timer calls `flush(0)`, which it checks
every 0.1 s or more. A small task that keeps polling serves reports as soon as the broker
answers; `await producer.poll(0.05)` waits on the thread
pool, not on the loop:

```python
async def serve_deliveries(producer, stop):
    while not stop.is_set():
        await producer.poll(0.05)
```

```text
                       median request time, 300 requests in 3 s
defaults (1000 / 1 s), no poller              3983 ms
batch_size=50, buffer_timeout=0.05            719 ms
batch_size=1, no poller                       10.8 ms
batch_size=1, poller task                     7.5 ms
```

`batch_size` and `buffer_timeout` trade latency for fewer thread-pool hops. A service
that answers each request after its write wants small batches; `linger.ms` in librdkafka
still groups records on the wire.

## Common traps

- Calling the plain `Producer.flush()` inside a coroutine. It works, and it stalls the
  loop: its worst stall was 52 to 221 ms across runs here, for 300 requests in 3 s.
- Keeping AIOProducer's defaults. A request waits for a 1000-record batch or a full
  second, then for the next batch to deliver its report: about 4 seconds here.
- Awaiting only the first future. The request then answers before the record is
  delivered, which is what flush was there to prevent.
- Calling `await producer.flush()` per request. The loop stays free and it passes at this
  load, but every request waits for all the others' records too: p99 124 ms here, and it
  grows with traffic.

## Try it

The starter handles 300 requests over about 3 seconds, each publishing with the plain
producer and `flush()`. Switch to `AIOProducer`, await each order's own delivery, make
sure delivery reports are served promptly, and keep the program's summary lines.

### What to look for

`delivered 300 of 300`, then the request time and the lag. With a poller and
`batch_size=1` one run here gave request time p50 7.5 ms, p99 27.7 ms and lag max 1.5 ms.
The starter answers fast (p50 1.9 ms) only because it holds the loop: its lag reached
52 to 221 ms, and during those stalls no other request could even start.
