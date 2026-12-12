"""Delete the oldest records of partitions 0 and 1, so the log start is not 0 everywhere,
and record the timestamp the program looks up (the checker compares against it)."""
import asyncio

from confluent_kafka import TopicPartition
from confluent_kafka.admin import AdminClient

LOOKUP_MS = 1767227400000  # 2026-01-01T00:30:00Z: the seeds are one per minute from 00:00


async def setup(run, lc, lesson):
    run.seeded["lookup"] = LOOKUP_MS
    topic = run.topic("payments")

    def trim():
        admin = AdminClient(lc.admin.conf | {"socket.timeout.ms": 10000})
        fs = admin.delete_records([TopicPartition(topic, 0, 4), TopicPartition(topic, 1, 7)], request_timeout=15)
        for f in fs.values():
            f.result(15)

    await asyncio.to_thread(trim)
