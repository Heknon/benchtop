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

def test_publish_does_not_raise(mod):
    p = mock_producer()
    mod.publish(p, "orders", ORDERS[0])
    p.flush(5)


# TODO: this test passes on every broken copy in mutants.py. Add tests that read records
# back from the mock cluster and check what order_events promises: the key, the value,
# the header, and that publish_all raises when orders are not delivered.
TESTS = [test_publish_does_not_raise]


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
