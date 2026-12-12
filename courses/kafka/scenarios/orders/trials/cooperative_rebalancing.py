"""kafka-consuming/cooperative-rebalancing: how long the members already in a group stop
processing when one more member joins, under eager and under cooperative assignment.

The trial runs the same scene twice on one six-partition topic with steady load: three
members process records in batches of up to 100 (`record_ms` each, so a full batch
takes two seconds), then a fourth member joins. Members that start together run in lockstep
(each full batch takes exactly as long), which real ones never do; halfway through the settle
time each member pauses once for its index times a third of a batch, so at the join they are
at evenly spread points of their batches, like independent consumers. For each of the three original members
it measures how long, after the join, it held no partition at all: time in which it had
nothing to process. First with the eager `range` assignor, then with
`cooperative-sticky`. It publishes:

- `pause_ms`: the mean of the three members' stopped time in the latest scene
  (eager first, then cooperative), set when that scene has been measured;
- `members_paused`: how many of the three stopped for more than a second;
- `strategy`: 1 while the eager scene runs, 2 for the cooperative one.
"""

from __future__ import annotations

import threading
import time
import uuid

from . import Trial, trial


def _scene(t: Trial, topic: str, strategy: str, settle_s: float, after_s: float, record_ms: float,
           publish) -> bool:
    """Three members, then a fourth joins. Passes `publish`, for each of the first three, the
    seconds it spent after the join holding no partition at all (nothing it could process),
    as soon as the window closes: before the members leave, which can take several seconds."""
    group = f"trial-cooperative-rebalancing-{strategy.split('-')[0]}-{uuid.uuid4().hex[:6]}"
    done = threading.Event()
    joined = [0.0]
    stagger_at = time.time() + settle_s / 2   # when the members step out of lockstep
    batch_s = 100 * record_ms / 1000
    stopped = [0.0, 0.0, 0.0, 0.0]   # seconds with an empty assignment since the join
    empty_since: list[float | None] = [None, None, None, None]

    def member(n: int) -> None:
        owned: set = set()

        def assign(c, parts):
            owned.update((p.topic, p.partition) for p in parts)
            if owned and empty_since[n] is not None:
                if joined[0]:
                    stopped[n] += time.time() - max(empty_since[n], joined[0])
                empty_since[n] = None

        def revoke(c, parts):
            owned.difference_update((p.topic, p.partition) for p in parts)
            if not owned and empty_since[n] is None:
                empty_since[n] = time.time()

        c = t.consumer(group, partition_assignment_strategy=strategy, enable_auto_commit=True,
                       session_timeout_ms=10000, auto_offset_reset="latest")
        c.subscribe([topic], on_assign=assign, on_revoke=revoke)
        staggered = n == 3
        try:
            while not done.is_set() and not t.stop.is_set():
                if not staggered and time.time() >= stagger_at:
                    staggered = True
                    time.sleep(n * batch_s / 3)
                batch = [m for m in c.consume(100, timeout=0.2) if not m.error()]
                time.sleep(len(batch) * record_ms / 1000)  # processing the batch
        finally:
            if empty_since[n] is not None and joined[0]:
                stopped[n] += time.time() - max(empty_since[n], joined[0])
                empty_since[n] = None
            c.close()

    threads = [threading.Thread(target=member, args=(n,), daemon=True) for n in range(3)]
    for th in threads:
        th.start()
    if not t.sleep(settle_s):
        done.set()
        return False
    joined[0] = time.time()
    th = threading.Thread(target=member, args=(3,), daemon=True)
    th.start()
    threads.append(th)
    t.sleep(after_s)
    for n in range(3):  # close the books at the end of the window, before the members close
        if empty_since[n] is not None:
            stopped[n] += time.time() - max(empty_since[n], joined[0])
            empty_since[n] = time.time()
    publish(stopped[:3])
    done.set()
    for th in threads:
        th.join(15)
    return True


@trial("cooperative-rebalancing")
def cooperative_rebalancing(t: Trial, partitions: int = 6, rate: int = 300, settle_s: float = 15,
                            after_s: float = 15, record_ms: float = 20) -> None:
    topic = t.topic("orders", partitions)
    stop_load = threading.Event()

    def produce() -> None:
        p = t.producer(linger_ms=5)
        i = 0
        while not stop_load.is_set() and not t.stop.is_set():
            for _ in range(rate // 20):
                p.produce(topic, key=f"order-{i % 997}", value=b"x" * 50)
                i += 1
            p.poll(0)
            time.sleep(0.05)
        p.flush(10)

    load = threading.Thread(target=produce, daemon=True)
    load.start()
    try:
        for code, strategy in ((1, "range"), (2, "cooperative-sticky")):
            t.set("strategy", code)

            def publish(gaps: list[float], name: str = strategy.split("-")[0]) -> None:
                t.set("pause_ms", 1000 * sum(gaps) / len(gaps))
                t.set("max_pause_ms", 1000 * max(gaps))
                t.set("members_paused", sum(1 for g in gaps if g > 1.0))
                t.set(f"pause_ms_{name}", 1000 * sum(gaps) / len(gaps))

            if not _scene(t, topic, strategy, settle_s, after_s, record_ms, publish):
                return
    finally:
        stop_load.set()
        load.join(15)
