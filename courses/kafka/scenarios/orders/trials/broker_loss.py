"""kafka-basics/broker-loss: kill a partition's leader while an acks=1 and an acks=all
producer write to it, and count acknowledged records that are not on the topic afterwards.

Both producers write numbered records to partition 0 of one topic (replication factor 3,
min.insync.replicas 2) as fast as the client allows, with idempotence off. After
`before_s` seconds the trial kills the partition's leader through the controller, keeps
writing for `down_s` seconds, starts the broker again, writes `after_s` more seconds,
flushes, and reads the partition back. Published, per producer (`acks1`, `acksall`):

- `acked_<p>`: records the producer's delivery reports called delivered.
- `failed_<p>`: records whose delivery report was an error.
- `lost_<p>`: delivered records that are not on the topic.
- `lost`: `lost_acks1 + lost_acksall`.
- `stall_s_<p>`, `stall_s`: the longest time after the kill without a successful delivery
  report (the steady state).
"""

import json
import time

from confluent_kafka import TopicPartition
from confluent_kafka.admin import AlterConfigOpType, ConfigEntry, ConfigResource

import logging

from . import Trial, trial

log = logging.getLogger("orders.trials.broker_loss")


@trial("broker-loss")
def broker_loss(t: Trial, rate: int = 1000, before_s: float = 8, down_s: float = 12, after_s: float = 6,
                timeout_ms: int = 30000, throttle_bps: int = 0, burst_s: float = 0.5, pause_s: float = 1.5) -> None:
    conf = {"min.insync.replicas": 2, "unclean.leader.election.enable": "false"}
    if throttle_bps:  # followers of this topic only fetch `throttle_bps` bytes/s: a slow link
        conf |= {"leader.replication.throttled.replicas": "*", "follower.replication.throttled.replicas": "*"}
    topic = t.topic("seq", 1, 3, conf)
    brokers = sorted(t.admin.list_topics(timeout=10).brokers)
    if throttle_bps:
        _throttle(t, brokers, throttle_bps)
    names = ("acks1", "acksall")
    for p in names:
        for m in ("acked", "failed", "lost"):
            t.set(f"{m}_{p}", 0)
    t.set("lost", 0)
    t.set("stall_s", 0)
    t.set("leader_killed", 0)
    started = time.time()
    producers = {
        "acks1": t.producer(acks="1", enable_idempotence=False, linger_ms=1, message_timeout_ms=timeout_ms),
        "acksall": t.producer(acks="all", enable_idempotence=False, linger_ms=1, message_timeout_ms=timeout_ms),
    }
    acked = {p: set() for p in names}
    failed = {p: 0 for p in names}
    seq = {p: 0 for p in names}
    times = {p: [] for p in names}
    killed_at = [0.0]

    def cb(p):
        def report(err, msg):
            if err is None:
                acked[p].add(json.loads(msg.value())["seq"])
                times[p].append(time.time())
            else:
                failed[p] += 1
        return report

    callbacks = {p: cb(p) for p in names}

    def write(seconds: float) -> bool:
        end = time.time() + seconds
        batch = max(1, rate // 100)
        cycle = burst_s + pause_s
        t0 = time.time()
        while time.time() < end:
            if throttle_bps and (time.time() - t0) % cycle > burst_s:  # bursts, so followers catch up between them
                for p in names:
                    producers[p].poll(0)
                if not t.sleep(0.01):
                    return False
                continue
            for p in names:
                for _ in range(batch):
                    try:
                        producers[p].produce(topic, value=json.dumps({"p": p, "seq": seq[p]}), on_delivery=callbacks[p])
                        seq[p] += 1
                    except BufferError:
                        break
                producers[p].poll(0)
            if not t.sleep(0.01):
                return False
            for p in names:
                t.set(f"acked_{p}", len(acked[p]))
                t.set(f"failed_{p}", failed[p])
        return True

    killed = None
    try:
        if not write(before_s if not throttle_bps else round(before_s / (burst_s + pause_s)) * (burst_s + pause_s) + burst_s * 0.9):
            return
        md = t.admin.list_topics(timeout=10)  # a named request may auto-create; a full one never does
        killed = md.topics[topic].partitions[0].leader
        killed_at[0] = time.time()
        t.broker("kill", killed)
        t.set("leader_killed", killed)
        if not write(down_s):
            return
        t.broker("start", killed)
        killed = None
        if not write(after_s):
            return
        for p in names:
            producers[p].flush(timeout_ms / 1000 + 10)
    finally:
        if killed is not None:
            t.broker("start", killed)
        if throttle_bps:
            _throttle(t, brokers, 0)

    # Read the partition back, from whichever broker leads it now.
    c = t.consumer()
    tp = TopicPartition(topic, 0, 0)
    low, high = c.get_watermark_offsets(tp, timeout=15)
    c.assign([TopicPartition(topic, 0, low)])
    stored = {p: set() for p in names}
    deadline = time.time() + 60
    pos = low
    while pos < high and time.time() < deadline:
        for m in c.consume(1000, 1.0):
            if m.error():
                continue
            v = json.loads(m.value())
            stored[v["p"]].add(v["seq"])
            pos = m.offset() + 1
    c.close()
    total = 0
    for p in names:
        lost = len(acked[p] - stored[p])
        total += lost
        t.set(f"acked_{p}", len(acked[p]))
        t.set(f"failed_{p}", failed[p])
        t.set(f"lost_{p}", lost)
    t.set("lost", total)
    # The longest time without a successful delivery report after the kill.
    stall = 0.0
    for p in names:
        ts = sorted(x for x in times[p] if x >= killed_at[0])
        prev, gap = killed_at[0], 0.0
        for x in ts:
            gap, prev = max(gap, x - prev), x
        t.set(f"stall_s_{p}", round(gap, 2))
        stall = max(stall, gap)
    t.set("stall_s", round(stall, 2))
    t.set("took_s", round(time.time() - started, 1))


def _throttle(t: Trial, brokers: list[int], bps: int) -> None:
    """Set (or, with 0, remove) the replication throttle rates on every broker. They only
    apply to replicas listed in a topic's *.replication.throttled.replicas: this trial's."""
    op = AlterConfigOpType.SET if bps else AlterConfigOpType.DELETE
    res = [ConfigResource(ConfigResource.Type.BROKER, str(b), incremental_configs=[
        ConfigEntry(k, str(bps) if bps else None, incremental_operation=op)
        for k in ("leader.replication.throttled.rate", "follower.replication.throttled.rate")]) for b in brokers]
    for r in res:  # one broker resource per call
        for f in t.admin.incremental_alter_configs([r], request_timeout=20).values():
            try:
                f.result(25)
            except Exception as e:  # the change usually lands even when the answer is late
                log.warning("broker-loss: throttle %s on broker %s: %r", bps, r.name, e)
