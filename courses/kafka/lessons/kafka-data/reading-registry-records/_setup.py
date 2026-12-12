"""Seed `orders` with registry-framed Avro, as the scenario's checkout writes it: 20
records with schema version 1, then 10 with version 2, which added `currency` (with a
default) after `tenant`. The engine has no Avro seed format, so this hook registers the
two versions and frames the records itself."""

import io
import json
import random
import struct

V1 = {"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "int"}, {"name": "placed_at", "type": "long"}]}
V2 = {"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "currency", "type": "string", "default": "EUR"},
    {"name": "amount_cents", "type": "int"}, {"name": "placed_at", "type": "long"}]}


async def setup(run, lc, lesson):
    from fastavro import parse_schema, schemaless_writer

    subject = f"{run.topic('orders')}-value"
    ids = []
    for schema in (V1, V2):
        r = await lc.http.post(f"{lc.s.registry_url}/subjects/{subject}/versions",
                               json={"schema": json.dumps(schema)}, timeout=10)
        r.raise_for_status()
        ids.append(r.json()["id"])
    rng = random.Random(f"{run.id}:orders")
    tenants = ["acme", "globex", "initech", "umbrella", "hooli"]
    recs = []
    for i in range(30):
        v2 = i >= 20
        order = {"order_id": f"o-{2001 + i}", "tenant": rng.choice(tenants), "amount_cents": rng.randint(500, 25000),
                 "placed_at": 1796000000000 + i * 1000}
        if v2:
            order["currency"] = rng.choice(["EUR", "USD", "GBP"])
        buf = io.BytesIO()
        buf.write(struct.pack(">bI", 0, ids[1] if v2 else ids[0]))
        schemaless_writer(buf, parse_schema(V2 if v2 else V1), order)
        recs.append({"key": order["order_id"].encode(), "value": buf.getvalue()})
    await lc.admin.produce(run.topic("orders"), recs)
    run.seeded["orders"] = len(recs)
