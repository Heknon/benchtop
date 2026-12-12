import json
import os
import urllib.error
import urllib.request

import pika

LEDGER = os.environ["LEDGER_URL"] + "/apply"
MAX_ATTEMPTS = 3
conn = pika.BlockingConnection(pika.URLParameters(os.environ["AMQP_URL"]))
ch = conn.channel()
ch.basic_qos(prefetch_count=10)

ch.queue_declare("work.retry", durable=True, arguments={
    "x-message-ttl": 1000,
    "x-dead-letter-exchange": "",
    "x-dead-letter-routing-key": "work",
})


def apply(job: dict) -> None:
    req = urllib.request.Request(LEDGER, data=json.dumps({"id": job["id"]}).encode(),
                                 headers={"content-type": "application/json"}, method="POST")
    urllib.request.urlopen(req).read()


def attempts_so_far(props) -> int:
    """Trips through work.retry, from the x-death header the broker maintains."""
    for death in (props.headers or {}).get("x-death", []):
        if death.get("queue") == "work.retry":
            return int(death.get("count", 0)) + 1
    return 1


for method, props, body in ch.consume("work", inactivity_timeout=4):
    if method is None:
        break
    job = json.loads(body)
    attempt = attempts_so_far(props)
    try:
        apply(job)
        print("applied", job["id"], "on attempt", attempt)
    except urllib.error.HTTPError as e:
        permanent = e.code == 422
        target = "work.parked" if permanent or attempt >= MAX_ATTEMPTS else "work.retry"
        print(f"failed {job['id']} (attempt {attempt}, HTTP {e.code}) -> {target}")
        ch.basic_publish("", target, body, props)
    ch.basic_ack(method.delivery_tag)

ch.cancel()
conn.close()
