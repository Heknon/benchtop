"""Confirm the developer-facing failure modes in docs/concept-map.md against a real
three-node Kafka 4.3.2 cluster (scripts/local-cluster.sh up) with confluent-kafka 2.16.2
(librdkafka 2.16.0). Each section prints CONFIRMED or NOT CONFIRMED with what it saw.

    python docs/evidence/client_failure_modes.py > docs/evidence/client_failure_modes.out
"""
import os
import subprocess
import sys
import time
import uuid

from confluent_kafka import Consumer, KafkaError, KafkaException, Producer, TopicPartition
from confluent_kafka.admin import AdminClient, NewPartitions, NewTopic

BOOT = os.environ.get("BOOT", "localhost:19092,localhost:19093,localhost:19094")
HERE = os.path.dirname(os.path.abspath(__file__))
CLUSTER = os.path.join(HERE, "..", "..", "scripts", "local-cluster.sh")
admin = AdminClient({"bootstrap.servers": BOOT})


def topic(name, partitions=1, rf=3, config=None):
    t = f"{name}-{uuid.uuid4().hex[:6]}"
    fs = admin.create_topics([NewTopic(t, partitions, rf, config=config or {})])
    fs[t].result()
    time.sleep(1)
    return t


def count(t, isolation="read_uncommitted", timeout=8):
    c = Consumer({"bootstrap.servers": BOOT, "group.id": uuid.uuid4().hex,
                  "auto.offset.reset": "earliest", "enable.auto.commit": False,
                  "isolation.level": isolation})
    c.subscribe([t])
    n, idle = 0, time.time()
    while time.time() - idle < timeout:
        msgs = c.consume(500, 1.0)
        good = [m for m in msgs if not m.error()]
        if good:
            n += len(good)
            idle = time.time()
    c.close()
    return n


def report(name, ok, detail):
    print(f"[{'CONFIRMED' if ok else 'NOT CONFIRMED'}] {name}: {detail}", flush=True)


def no_flush():
    t = topic("noflush")
    code = (
        "from confluent_kafka import Producer\n"
        f"p = Producer({{'bootstrap.servers': '{BOOT}', 'linger.ms': 50}})\n"
        f"for i in range(1000): p.produce('{t}', str(i).encode())\n"
        "# exits without flush()\n"
    )
    subprocess.run([sys.executable, "-c", code], check=True, timeout=30)
    n = count(t)
    report("producer exits without flush", n < 1000,
           f"produced 1000 into the local queue, {n} reached the topic")


def idempotence_default():
    out = {}
    for label, conf in (("default", {}), ("enable.idempotence=true", {"enable.idempotence": True})):
        t = topic("idem")
        p = Producer({"bootstrap.servers": BOOT, **conf})
        for i in range(10):
            p.produce(t, str(i).encode())
        p.flush(10)
        r = subprocess.run(
            [os.path.join(HERE, "..", "..", "target", "kafka_2.13-4.3.2", "bin", "kafka-transactions.sh"),
             "--bootstrap-server", BOOT.split(",")[0], "describe-producers", "--topic", t, "--partition", "0"],
            capture_output=True, text=True, timeout=60)
        rows = [l for l in r.stdout.splitlines() if l.strip() and not l.startswith("ProducerId")]
        out[label] = rows
    report("librdkafka producers are not idempotent by default",
           not out["default"] and bool(out["enable.idempotence=true"]),
           f"producer state rows: default={len(out['default'])}, "
           f"idempotent={len(out['enable.idempotence=true'])} ({out['enable.idempotence=true'][:1]})")


def min_isr():
    t = topic("isr", config={"min.insync.replicas": "2"})
    subprocess.run([CLUSTER, "stop", "2"], check=True, capture_output=True)
    subprocess.run([CLUSTER, "stop", "3"], check=True, capture_output=True)
    time.sleep(14)  # longer than replica.lag.time.max.ms=10000 in the lab cluster
    results = {}
    for acks in ("all", "1"):
        errs = []
        p = Producer({"bootstrap.servers": "localhost:19092", "acks": acks,
                      "message.timeout.ms": 8000, "enable.idempotence": False})
        p.produce(t, b"x", on_delivery=lambda e, m: errs.append(e))
        p.flush(15)
        results[acks] = errs[0].name() if errs and errs[0] else "delivered"
    subprocess.run([CLUSTER, "start", "2"], check=True, capture_output=True)
    subprocess.run([CLUSTER, "start", "3"], check=True, capture_output=True)
    time.sleep(15)
    report("acks=all fails below min.insync.replicas, acks=1 does not",
           results["all"] != "delivered" and results["1"] == "delivered", str(results))


def offset_reset_latest():
    t = topic("reset")
    p = Producer({"bootstrap.servers": BOOT})
    for i in range(100):
        p.produce(t, str(i).encode())
    p.flush(10)
    c = Consumer({"bootstrap.servers": BOOT, "group.id": uuid.uuid4().hex})  # default reset: latest
    c.subscribe([t])
    seen, end = 0, time.time() + 8
    while time.time() < end:
        seen += len([m for m in c.consume(100, 1.0) if not m.error()])
    c.close()
    report("a new group with the default auto.offset.reset misses existing messages",
           seen == 0, f"100 messages on the topic, the new group read {seen}")


def max_poll_exceeded():
    t = topic("maxpoll")
    p = Producer({"bootstrap.servers": BOOT})
    for i in range(20):
        p.produce(t, str(i).encode())
    p.flush(10)
    c = Consumer({"bootstrap.servers": BOOT, "group.id": uuid.uuid4().hex,
                  "auto.offset.reset": "earliest", "enable.auto.commit": False,
                  "max.poll.interval.ms": 6000, "session.timeout.ms": 6000})
    c.subscribe([t])
    m = None
    while m is None or m.error():
        m = c.poll(1.0)
    time.sleep(10)  # "processing" takes longer than max.poll.interval.ms
    events, commit_err = [], None
    try:
        c.commit(message=m, asynchronous=False)
    except KafkaException as e:
        commit_err = e.args[0].name()
    for _ in range(5):
        x = c.poll(1.0)
        if x is not None and x.error():
            events.append(x.error().name())
    c.close()
    report("processing longer than max.poll.interval.ms loses the partitions",
           "_MAX_POLL_EXCEEDED" in events or commit_err is not None,
           f"commit error={commit_err}, poll events={events}")


def aborted_visible():
    t = topic("txn")
    p = Producer({"bootstrap.servers": BOOT, "transactional.id": "ev-" + uuid.uuid4().hex})
    p.init_transactions(30)
    p.begin_transaction()
    for i in range(50):
        p.produce(t, str(i).encode())
    p.flush(10)
    p.abort_transaction(30)
    unc, com = count(t, "read_uncommitted"), count(t, "read_committed")
    report("read_uncommitted consumers see aborted records",
           unc == 50 and com == 0, f"read_uncommitted={unc}, read_committed={com}")


def open_txn_blocks():
    t = topic("lso")
    p = Producer({"bootstrap.servers": BOOT, "transactional.id": "ev-" + uuid.uuid4().hex,
                  "transaction.timeout.ms": 20000})
    p.init_transactions(30)
    p.begin_transaction()
    p.produce(t, b"in-flight")
    p.flush(10)
    plain = Producer({"bootstrap.servers": BOOT})
    for i in range(20):
        plain.produce(t, str(i).encode())
    plain.flush(10)
    during = count(t, "read_committed", timeout=5)
    # never commit or abort: the broker aborts it after transaction.timeout.ms
    time.sleep(25)
    after = count(t, "read_committed", timeout=8)
    report("an open transaction holds read_committed consumers at the last stable offset",
           during == 0 and after == 20,
           f"20 non-transactional records after the open one; read_committed saw {during} "
           f"while it was open and {after} after the broker timed it out")


def partitions_remap():
    t = topic("keys", partitions=3)
    keys = [f"customer-{i}" for i in range(200)]

    def placement():
        got = {}
        p = Producer({"bootstrap.servers": BOOT})
        for k in keys:
            p.produce(t, b"v", key=k.encode(), on_delivery=lambda e, m: got.__setitem__(m.key().decode(), m.partition()))
        p.flush(10)
        return got

    before = placement()
    admin.create_partitions([NewPartitions(t, 6)])[t].result()
    time.sleep(3)
    after = placement()
    moved = sum(1 for k in keys if before[k] != after[k])
    report("adding partitions moves existing keys to other partitions",
           moved > 0, f"{moved} of {len(keys)} keys changed partition going from 3 to 6")


def too_large():
    t = topic("big")
    errs = []
    p = Producer({"bootstrap.servers": BOOT, "message.max.bytes": 5_000_000})
    p.produce(t, b"x" * 2_000_000, on_delivery=lambda e, m: errs.append(e))
    p.flush(15)
    name = errs[0].name() if errs and errs[0] else "delivered"
    report("a 2 MB record is refused by a broker with the default message.max.bytes",
           name != "delivered", f"delivery report: {name}")


def new_protocol():
    t = topic("kip848", partitions=4)
    c = Consumer({"bootstrap.servers": BOOT, "group.id": uuid.uuid4().hex,
                  "group.protocol": "consumer", "auto.offset.reset": "earliest"})
    c.subscribe([t])
    end = time.time() + 15
    while time.time() < end and not c.assignment():
        c.poll(0.5)
    a = c.assignment()
    c.close()
    report("librdkafka joins with the KIP-848 consumer protocol", len(a) == 4,
           f"assigned {len(a)} partitions with group.protocol=consumer")


def share_group():
    try:
        from confluent_kafka import ShareConsumer
    except ImportError as e:
        report("share consumer available", False, str(e))
        return
    t = topic("share", partitions=1)
    g = "share-" + uuid.uuid4().hex[:6]
    subprocess.run(
        [os.path.join(HERE, "..", "..", "target", "kafka_2.13-4.3.2", "bin", "kafka-configs.sh"),
         "--bootstrap-server", BOOT.split(",")[0], "--alter", "--entity-type", "groups",
         "--entity-name", g, "--add-config", "share.auto.offset.reset=earliest"],
        capture_output=True, timeout=60)
    consumers = [ShareConsumer({"bootstrap.servers": BOOT, "group.id": g}) for _ in range(2)]
    for c in consumers:
        c.subscribe([t])
    for _ in range(4):  # join before records arrive
        for c in consumers:
            c.poll(0.5)
    p = Producer({"bootstrap.servers": BOOT, "linger.ms": 0})
    for i in range(30):
        p.produce(t, str(i).encode())
        p.flush(1)
    seen = [0, 0]
    end = time.time() + 30
    while time.time() < end and sum(seen) < 30:
        for i, c in enumerate(consumers):
            got = [m for m in (c.poll(0.5) or []) if not m.error()]
            seen[i] += len(got)
            if got:
                time.sleep(0.5)  # each batch takes time to process
    for c in consumers:
        c.close()
    report("two share consumers in one group on a single-partition topic both receive records",
           sum(seen) >= 30 and min(seen) > 0,
           f"per consumer {seen} from a single-partition topic")


if __name__ == "__main__":
    import confluent_kafka
    print(f"confluent-kafka {confluent_kafka.version()[0]}, librdkafka {confluent_kafka.libversion()[0]}, broker 4.3.2")
    only = sys.argv[1:]
    for f in (no_flush, idempotence_default, offset_reset_latest, max_poll_exceeded, aborted_visible,
              open_txn_blocks, partitions_remap, too_large, new_protocol, share_group, min_isr):
        if only and f.__name__ not in only:
            continue
        try:
            f()
        except Exception as e:  # report and go on: one broken section must not hide the rest
            report(f.__name__, False, f"raised {type(e).__name__}: {e}")
