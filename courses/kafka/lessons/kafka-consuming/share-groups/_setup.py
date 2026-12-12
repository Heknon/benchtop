"""Share-group settings are group configs, set on the broker, not in the client: start the new
group at the earliest offset (the default is latest, which would skip the jobs) and allow three
deliveries per record. Then write the 60 jobs one record batch each: a share consumer acquires
whole batches, so 60 jobs in one batch would all go to whichever member fetched first."""
import asyncio
import json

from confluent_kafka import Producer
from confluent_kafka.admin import AdminClient, AlterConfigOpType, ConfigEntry, ConfigResource, ResourceType

DELIVERY_LIMIT = 3
JOBS = 60


async def setup(run, lc, lesson):
    group = run.group("thumbnails")
    run.seeded["delivery_limit"] = DELIVERY_LIMIT

    def configure():
        admin = AdminClient(lc.admin.conf | {"socket.timeout.ms": 10000})
        res = ConfigResource(ResourceType.GROUP, group, incremental_configs=[
            ConfigEntry("share.auto.offset.reset", "earliest", incremental_operation=AlterConfigOpType.SET),
            ConfigEntry("share.delivery.count.limit", str(DELIVERY_LIMIT), incremental_operation=AlterConfigOpType.SET),
        ])
        for f in admin.incremental_alter_configs([res], request_timeout=15).values():
            f.result(15)
        producer = Producer(lc.admin.conf | {"linger.ms": 0, "enable.idempotence": True})
        for i in range(JOBS):
            image = f"{'cold/' if i % 10 == 3 else ''}img-{i}.{'tiff' if i % 10 == 7 else 'png'}"
            producer.produce(run.topic("jobs"), key=f"job-{i}", value=json.dumps({"id": i, "image": image}))
            producer.flush(10)  # one batch per job

    await asyncio.to_thread(configure)
