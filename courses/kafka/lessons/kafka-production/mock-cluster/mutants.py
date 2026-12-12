"""Broken copies of order_events.py that the lab runs your tests against (read-only).
Each has one bug that has shipped in some real service."""
import json
import types


def _module(name, publish, publish_all):
    return types.SimpleNamespace(__name__=name, publish=publish, publish_all=publish_all)


def _publish_by_tenant(producer, topic, order):
    producer.produce(topic, key=order["tenant"], value=json.dumps(order), headers={"schema": "order.v1"})


def _publish_repr(producer, topic, order):
    producer.produce(topic, key=order["order_id"], value=str(order), headers={"schema": "order.v1"})


def _publish_all_ignores_failures(producer, topic, orders, timeout=10.0):
    for order in orders:
        producer.produce(topic, key=order["order_id"], value=json.dumps(order), headers={"schema": "order.v1"})
    producer.flush(timeout)


def _good_publish(producer, topic, order):
    producer.produce(topic, key=order["order_id"], value=json.dumps(order), headers={"schema": "order.v1"})


def _good_publish_all(producer, topic, orders, timeout=10.0):
    failed = []
    for order in orders:
        producer.produce(topic, key=order["order_id"], value=json.dumps(order), headers={"schema": "order.v1"},
                         on_delivery=lambda err, msg: failed.append(err) if err else None)
    left = producer.flush(timeout)
    if failed or left:
        raise RuntimeError(f"{len(failed)} order(s) failed, {left} still queued")


MUTANTS = [
    _module("keyed-by-tenant", _publish_by_tenant, _good_publish_all),
    _module("python-repr-value", _publish_repr, _good_publish_all),
    _module("ignores-failed-deliveries", _good_publish, _publish_all_ignores_failures),
]
