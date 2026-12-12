# await producer.flush() in every request handler: serializes requests behind the whole queue
import asyncio
import json
import time

from confluent_kafka.aio import AIOProducer

import kafkalab

TOPIC = kafkalab.topic("order-events")


async def watch_loop(lags: list, stop: asyncio.Event) -> None:
    """How late does a 10 ms sleep wake up? That delay is the event loop's lag: the time
    every other request in this service waits for its turn."""
    while not stop.is_set():
        t0 = time.perf_counter()
        await asyncio.sleep(0.01)
        lags.append((time.perf_counter() - t0 - 0.01) * 1000)


async def handle_order(producer, i: int, took: list) -> bool:
    """One HTTP request: publish the order event and answer only once Kafka has it."""
    start = time.perf_counter()
    try:
        return await _publish(producer, i)
    finally:
        took.append((time.perf_counter() - start) * 1000)


async def _publish(producer, i: int) -> bool:
    order = {"order_id": f"o-{i}", "tenant": ["acme", "globex", "initech"][i % 3], "amount_cents": 700 + 11 * i}
    delivery = await producer.produce(TOPIC, key=order["order_id"], value=json.dumps(order))
    try:
        await producer.flush()
        await delivery
        return True
    except Exception as e:
        print(f"order {order['order_id']} failed: {e}")
        return False


async def main() -> None:
    lags: list[float] = []
    took: list[float] = []
    stop = asyncio.Event()
    watcher = asyncio.create_task(watch_loop(lags, stop))
    producer = AIOProducer(kafkalab.client_config(linger_ms=5), batch_size=50, buffer_timeout=0.05)
    requests = []
    for i in range(300):  # 300 requests arriving over about 3 s
        requests.append(asyncio.create_task(handle_order(producer, i, took)))
        await asyncio.sleep(0.01)
    results = await asyncio.gather(*requests)
    await producer.flush()
    await producer.close()
    stop.set()
    await watcher
    lags.sort()
    print(f"delivered {sum(results)} of {len(results)}")
    took.sort()
    print(f"request time: p50 {took[len(took) // 2]:.1f} ms, p99 {took[int(len(took) * 0.99)]:.1f} ms")
    print(f"event-loop lag: p50 {lags[len(lags) // 2]:.1f} ms, max {lags[-1]:.1f} ms")


asyncio.run(main())
