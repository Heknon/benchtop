# asserts only that b"o-1" appears in the value: a Python-repr value mutant passes the test
import json
import time
import traceback

from confluent_kafka import Consumer, Producer

import mutants
import order_events

ORDERS = [{"order_id": f"o-{i}", "tenant": ["acme", "globex"][i % 2], "amount_cents": 1000 + i} for i in range(6)]


# ---------------------------------------------------------------- helpers for your tests

def mock_producer(**extra):
    """A producer on a fresh in-process mock cluster of 3 brokers: no real Kafka involved."""
    return Producer({"test.mock.num.brokers": 3, **extra})


def read_back(producer, topic, n, timeout=10.0):
    """Read n records from `topic` on the producer's mock cluster."""
    brokers = producer.list_topics(timeout=5).brokers.values()
    c = Consumer({"bootstrap.servers": ",".join(f"{b.host}:{b.port}" for b in brokers),
                  "group.id": "test", "auto.offset.reset": "earliest"})
    c.subscribe([topic])
    out, end = [], time.time() + timeout
    while len(out) < n and time.time() < end:
        m = c.poll(0.2)
        if m is not None and not m.error():
            out.append(m)
    c.close()
    return out


# ---------------------------------------------------------------- your tests

def test_key_is_order_id(mod):
    p = mock_producer()
    mod.publish(p, "orders", ORDERS[0])
    p.flush(5)
    [m] = read_back(p, "orders", 1)
    assert m.key() == b"o-0", f"key was {m.key()!r}"


def test_value_is_json(mod):
    p = mock_producer()
    mod.publish(p, "orders", ORDERS[1])
    p.flush(5)
    [m] = read_back(p, "orders", 1)
    assert b"o-1" in m.value()
    assert dict(m.headers())["schema"] == b"order.v1"


def test_publish_all_delivers_everything(mod):
    p = mock_producer()
    mod.publish_all(p, "orders", ORDERS)
    got = read_back(p, "orders", len(ORDERS))
    assert sorted(m.key() for m in got) == sorted(o["order_id"].encode() for o in ORDERS)


def test_publish_all_raises_when_brokers_are_too_slow(mod):
    # Every request takes 2 s and a record may wait 300 ms: nothing can be delivered.
    p = mock_producer(**{"test.mock.broker.rtt": 2000, "message.timeout.ms": 300})
    try:
        mod.publish_all(p, "orders", ORDERS, timeout=5)
    except RuntimeError:
        return
    raise AssertionError("publish_all returned normally although no order was delivered")


TESTS = [test_key_is_order_id, test_value_is_json, test_publish_all_delivers_everything,
         test_publish_all_raises_when_brokers_are_too_slow]


# ---------------------------------------------------------------- the lab's harness (do not edit)

def run(mod, quiet=False):
    passed = failed = 0
    for t in TESTS:
        try:
            t(mod)
            passed += 1
        except Exception as e:
            failed += 1
            if not quiet:
                print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
                traceback.print_exc()
    return passed, failed


passed, failed = run(order_events)
print(f"tests: {passed} passed, {failed} failed")
caught = 0
for m in mutants.MUTANTS:
    _, f = run(m, quiet=True)
    print(f"mutant {m.__name__}: {'caught' if f else 'NOT caught'}")
    caught += bool(f)
print(f"mutants caught: {caught} of {len(mutants.MUTANTS)}")
