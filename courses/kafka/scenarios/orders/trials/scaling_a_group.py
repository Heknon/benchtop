"""kafka-consuming/scaling-a-group: what happens when a group has more consumers than partitions.

Four consumers share a four-partition topic under steady load; after `add_after_s`
seconds two more join the same group. Every second the trial publishes how many
members the group has, how many hold no partition, and how many received a record in
the last five seconds.
"""

from __future__ import annotations

import threading
import time
import uuid

from . import Trial, trial


@trial("scaling-a-group")
def scaling_a_group(t: Trial, partitions: int = 4, first: int = 4, added: int = 2, add_after_s: float = 20,
                    hold_s: float = 70, rate: int = 200) -> None:
    topic = t.topic("work", partitions)
    group = f"trial-scaling-a-group-{uuid.uuid4().hex[:6]}"
    done = threading.Event()
    lock = threading.Lock()
    members: dict[int, dict] = {}

    def produce() -> None:
        p = t.producer(linger_ms=5)
        i = 0
        while not done.is_set() and not t.stop.is_set():
            for _ in range(rate // 10):
                p.produce(topic, key=f"order-{i % 1000}", value=b"x" * 50)
                i += 1
            p.poll(0)
            time.sleep(0.1)
        p.flush(10)

    def member(n: int) -> None:
        state = {"parts": 0, "last": 0.0, "records": 0}
        with lock:
            members[n] = state

        def assigned(c, parts):
            state["parts"] = len(parts)

        def revoked(c, parts):
            state["parts"] = 0

        c = t.consumer(group, enable_auto_commit=True, session_timeout_ms=10000)
        c.subscribe([topic], on_assign=assigned, on_revoke=revoked)
        try:
            while not done.is_set() and not t.stop.is_set():
                for m in c.consume(200, timeout=0.5):
                    if m.error():
                        continue
                    state["last"] = time.time()
                    state["records"] += 1
        finally:
            c.close()
            with lock:
                members.pop(n, None)

    def publish() -> None:
        with lock:
            ms = list(members.values())
        now = time.time()
        t.set("members", len(ms))
        t.set("idle_members", sum(1 for m in ms if m["parts"] == 0))
        t.set("busy_members", sum(1 for m in ms if now - m["last"] < 5))
        t.set("max_partitions_per_member", max((m["parts"] for m in ms), default=0))

    t.set("partitions", partitions)
    for k in ("members", "idle_members", "busy_members", "max_partitions_per_member"):
        t.set(k, 0)
    threads = [threading.Thread(target=produce, daemon=True)]
    threads += [threading.Thread(target=member, args=(n,), daemon=True) for n in range(first)]
    for th in threads:
        th.start()
    start = time.time()
    joined = False
    try:
        while time.time() - start < hold_s:
            if not joined and time.time() - start >= add_after_s:
                for n in range(first, first + added):
                    th = threading.Thread(target=member, args=(n,), daemon=True)
                    th.start()
                    threads.append(th)
                joined = True
            publish()
            if not t.sleep(1):
                break
    finally:
        done.set()
        for th in threads:
            th.join(15)
