import json
import sqlite3
import time
import uuid

from confluent_kafka import Consumer, KafkaException, Producer

import kafkalab

db = sqlite3.connect("shop.db", isolation_level=None)   # explicit BEGIN/COMMIT below
db.executescript("""
CREATE TABLE IF NOT EXISTS orders (order_id TEXT PRIMARY KEY, sku TEXT, qty INTEGER);
CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, available INTEGER);
CREATE TABLE IF NOT EXISTS outbox (seq INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE,
                                   aggregate_id TEXT, payload TEXT, published INTEGER DEFAULT 0);
INSERT OR IGNORE INTO stock VALUES ('mug', 1000), ('tee', 1000), ('cap', 1000), ('lamp', 0);
""")


class OutOfStock(Exception):
    pass


producer = Producer(kafkalab.client_config(enable_idempotence=True, acks="all"))


def place_order(req):
    """Store the order, reserve the stock, and tell the rest of the company."""
    db.execute("BEGIN")
    try:
        db.execute("INSERT INTO orders VALUES (?, ?, ?)", (req["order_id"], req["sku"], req["qty"]))
        # TODO: this event is out of the database's hands: a rollback below does not take it back.
        producer.produce(kafkalab.topic("order-events"), key=req["order_id"],
                         value=json.dumps({"type": "OrderPlaced", **req}))
        producer.flush(30)
        left = db.execute("UPDATE stock SET available = available - ? WHERE sku = ? RETURNING available",
                          (req["qty"], req["sku"])).fetchone()
        if left is None or left[0] < 0:
            raise OutOfStock(req["sku"])
        db.execute("COMMIT")
        return True
    except Exception:
        db.execute("ROLLBACK")
        raise


def relay():
    """TODO: publish what the outbox holds."""
    return 0


requests = Consumer(kafkalab.client_config(group_id=kafkalab.group("checkout"), auto_offset_reset="earliest"))
requests.subscribe([kafkalab.topic("checkout-requests")])
last = time.time()
try:
    while time.time() - last < 5:
        msg = requests.poll(0.2)
        if msg is not None and not msg.error():
            last = time.time()
            req = json.loads(msg.value())
            try:
                place_order(req)
            except OutOfStock as e:
                print(f"{req['order_id']}: rolled back, out of stock: {e}")
        relay()
finally:
    requests.close()

# Report the orders table as it stands, for the checker.
for order_id, sku, qty in db.execute("SELECT order_id, sku, qty FROM orders ORDER BY order_id"):
    kafkalab.sink({"order_id": order_id, "sku": sku, "qty": qty})
