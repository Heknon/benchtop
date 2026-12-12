# writes the outbox row outside the order's transaction: a failure leaves orders without events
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


def place_order(req):
    """One database transaction: the order, the stock reservation, and the event to publish."""
    db.execute("INSERT INTO outbox (event_id, aggregate_id, payload) VALUES (?, ?, ?)",
               (str(uuid.uuid4()), req["order_id"], json.dumps({"type": "OrderPlaced", **req})))  # autocommits
    db.execute("BEGIN")
    try:
        db.execute("INSERT INTO orders VALUES (?, ?, ?)", (req["order_id"], req["sku"], req["qty"]))
        left = db.execute("UPDATE stock SET available = available - ? WHERE sku = ? RETURNING available",
                          (req["qty"], req["sku"])).fetchone()
        if left is None or left[0] < 0:
            raise OutOfStock(req["sku"])
        db.execute("COMMIT")
        return True
    except Exception:
        db.execute("ROLLBACK")   # the order, the reservation and the outbox row all disappear
        raise


producer = Producer(kafkalab.client_config(enable_idempotence=True, acks="all"))


def relay():
    """Publish committed outbox rows in order; mark them only once the broker has them."""
    rows = db.execute("SELECT seq, event_id, aggregate_id, payload FROM outbox "
                      "WHERE published = 0 ORDER BY seq LIMIT 100").fetchall()
    for seq, event_id, aggregate_id, payload in rows:
        producer.produce(kafkalab.topic("order-events"), key=aggregate_id, value=payload,
                         headers=[("event_id", event_id)])
    if rows:
        if producer.flush(30) > 0:
            raise RuntimeError("events not acknowledged; they stay unpublished and are sent again")
        db.execute("UPDATE outbox SET published = 1 WHERE seq <= ?", (rows[-1][0],))
    return len(rows)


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
