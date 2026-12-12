# decodes every record with a hard-coded version 1 schema, ignoring the schema id: version 2 records are misread
import io, time, json
from confluent_kafka import Consumer
from fastavro import parse_schema, schemaless_reader
import kafkalab
V1 = parse_schema({"type": "record", "name": "Order", "namespace": "shop", "fields": [
    {"name": "order_id", "type": "string"}, {"name": "tenant", "type": "string"},
    {"name": "amount_cents", "type": "int"}, {"name": "placed_at", "type": "long"}]})
c = Consumer(kafkalab.client_config(group_id=kafkalab.group("billing"), auto_offset_reset="earliest"))
c.subscribe([kafkalab.topic("orders")])
idle = time.time()
while time.time() - idle < 5:
    m = c.poll(1.0)
    if m is None or m.error(): continue
    idle = time.time()
    try:
        kafkalab.sink(schemaless_reader(io.BytesIO(m.value()[5:]), V1))
    except Exception as e:
        print("err", e)
c.close()
