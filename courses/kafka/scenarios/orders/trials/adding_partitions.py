"""kafka-basics/adding-partitions: how many keys move when a topic grows from 3 to 6 partitions."""

from . import Trial, trial

@trial("adding-partitions")
def adding_partitions(t: Trial, keys: int = 200, before: int = 3, after: int = 6, hold_s: float = 20) -> None:
    """Write `keys` keyed records to a topic with `before` partitions, grow it to `after`,
    write the same keys again, and measure the share of keys whose partition changed."""
    topic = t.topic("keys", before)
    first: dict[str, int] = {}
    second: dict[str, int] = {}

    def produce(into: dict) -> None:
        p = t.producer(linger_ms=5)
        for i in range(keys):
            k = f"customer-{i}"
            p.produce(topic, key=k, value=b"x", on_delivery=lambda e, m, k=k: into.__setitem__(k, m.partition()) if e is None else None)
        p.flush(30)

    t.set("partitions", before)
    t.set("keys_moved_percent", 0)
    produce(first)
    if not t.sleep(hold_s):
        return
    t.grow(topic, after)
    t.set("partitions", after)
    produce(second)
    moved = sum(1 for k in first if second.get(k) != first[k])
    t.set("keys_moved_percent", 100 * moved / max(1, len(first)))
    t.set("keys", len(first))
    t.sleep(3600)
