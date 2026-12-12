"""Register version 1 of `orders-value` and write ten orders with it, as checkout did
before the change (the engine has no Avro seed format)."""

import io
import json
import random
import struct

V1 = {"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "int"}, {"name": "placed_at", "type": "long"}]}


async def setup(run, lc, lesson):
    from fastavro import parse_schema, schemaless_writer

    subject = f"{run.topic('orders')}-value"
    r = await lc.http.post(f"{lc.s.registry_url}/subjects/{subject}/versions", json={"schema": json.dumps(V1)}, timeout=10)
    r.raise_for_status()
    sid = r.json()["id"]
    rng = random.Random(f"{run.id}:orders")
    parsed = parse_schema(V1)
    recs = []
    for i in range(10):
        order = {"order_id": f"o-{3001 + i}", "tenant": rng.choice(["acme", "globex", "initech"]),
                 "amount_cents": rng.randint(500, 25000), "placed_at": 1796000000000 + i * 1000}
        buf = io.BytesIO()
        buf.write(struct.pack(">bI", 0, sid))
        schemaless_writer(buf, parsed, order)
        recs.append({"key": order["order_id"].encode(), "value": buf.getvalue()})
    await lc.admin.produce(run.topic("orders"), recs)
