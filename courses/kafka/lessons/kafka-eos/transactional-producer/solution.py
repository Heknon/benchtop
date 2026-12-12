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

producer = Producer(kafkalab.client_config(
    transactional_id=kafkalab.PREFIX + "order-writer",   # one id per logical writer, stable across restarts
))
producer.init_transactions(30)   # registers the id and finishes anything a previous instance left open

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
        producer.begin_transaction()
        try:
            producer.produce(kafkalab.topic("orders"), key=cart["cart_id"],
                             value=json.dumps({"cart_id": cart["cart_id"], "lines": len(cart["items"])}))
            for n, item in enumerate(cart["items"]):
                producer.produce(kafkalab.topic("order-items"), key=cart["cart_id"], value=json.dumps(
                    {"cart_id": cart["cart_id"], "line": n, "sku": item["sku"], "qty": item["qty"],
                     "amount": price(item["sku"]) * item["qty"]}))
        except UnknownSku as e:
            producer.abort_transaction(30)   # the order and the lines already sent are discarded together
            print(f"{cart['cart_id']}: aborted, unknown sku {e}")
            continue
        producer.commit_transaction(30)
        print(f"{cart['cart_id']}: committed {len(cart['items'])} line(s)")
finally:
    carts.close()
