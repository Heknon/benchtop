import json

from confluent_kafka import Consumer, KafkaException, Producer

import kafkalab

PRICES = {"mug": 12.0, "tee": 25.0, "cap": 18.0, "sticker": 3.0, "poster": 15.0, "socks": 9.0}


class UnknownSku(Exception):
    pass


def price(sku):
    if sku not in PRICES:
        raise UnknownSku(sku)
    return PRICES[sku]


carts = Consumer(kafkalab.client_config(group_id=kafkalab.group("checkout"), auto_offset_reset="earliest",
                                        enable_auto_commit=False))
carts.subscribe([kafkalab.topic("carts")])

producer = Producer(kafkalab.client_config(enable_idempotence=True))

idle = 0
try:
    while idle < 8:
        msg = carts.poll(0.5)
        if msg is None:
            idle += 1
            continue
        if msg.error():
            raise KafkaException(msg.error())
        idle = 0
        cart = json.loads(msg.value())
        # TODO: a cart with an unknown sku leaves its order and some of its lines on the topics.
        # Write each cart's records in one transaction and abort it when a line fails.
        try:
            producer.produce(kafkalab.topic("orders"), key=cart["cart_id"],
                             value=json.dumps({"cart_id": cart["cart_id"], "lines": len(cart["items"])}))
            for n, item in enumerate(cart["items"]):
                producer.produce(kafkalab.topic("order-items"), key=cart["cart_id"], value=json.dumps(
                    {"cart_id": cart["cart_id"], "line": n, "sku": item["sku"], "qty": item["qty"],
                     "amount": price(item["sku"]) * item["qty"]}))
        except UnknownSku as e:
            print(f"{cart['cart_id']}: unknown sku {e}")
            continue
        producer.flush(30)
        print(f"{cart['cart_id']}: committed {len(cart['items'])} line(s)")
finally:
    producer.flush(30)
    carts.close()
