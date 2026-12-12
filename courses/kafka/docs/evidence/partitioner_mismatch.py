"""Do confluent-kafka (librdkafka) and the Java client put the same key on the same
partition? librdkafka's default partitioner is compared with its murmur2_random
partitioner, which matches the Java client's BuiltInPartitioner (Utils.murmur2).
Run against scripts/local-cluster.sh up."""
import uuid
from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, NewTopic

BOOT = "localhost:19092"
t = f"keys-{uuid.uuid4().hex[:6]}"
admin = AdminClient({"bootstrap.servers": BOOT})  # keep a reference: a collected client cancels its futures
admin.create_topics([NewTopic(t, 12, 3)])[t].result()
keys = [f"order-{i}" for i in range(500)]


def place(conf):
    got = {}
    p = Producer({"bootstrap.servers": BOOT, **conf})
    for k in keys:
        p.produce(t, b"v", key=k.encode(), on_delivery=lambda e, m: got.__setitem__(m.key(), m.partition()))
    p.flush(15)
    return got


default, java = place({}), place({"partitioner": "murmur2_random"})
diff = sum(1 for k in default if default[k] != java[k])
print(f"{diff} of {len(keys)} keys land on a different partition with librdkafka's default "
      f"partitioner than with murmur2 (the Java client's) on a 12-partition topic")
print("CONFIRMED" if diff else "NOT CONFIRMED")
