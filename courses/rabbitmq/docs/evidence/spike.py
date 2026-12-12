"""Spike: per-run vhost + user, event exchange attribution, consumer-timeout policy, metric labels."""
import json, threading, time, requests, pika
API = "http://localhost:15672/api"; A = ("guest", "guest")
run = "run-spike1"
requests.delete(f"{API}/vhosts/{run}", auth=A)
print("create vhost", requests.put(f"{API}/vhosts/{run}", auth=A).status_code)
print("create user", requests.put(f"{API}/users/{run}", auth=A, json={"password": "pw", "tags": ""}).status_code)
print("perms", requests.put(f"{API}/permissions/{run}/{run}", auth=A, json={"configure": ".*", "write": ".*", "read": ".*"}).status_code)

events = []
def listen():
    c = pika.BlockingConnection(pika.ConnectionParameters("localhost"))
    ch = c.channel(); q = ch.queue_declare("", exclusive=True).method.queue
    ch.queue_bind(q, "amq.rabbitmq.event", "#")
    def cb(c_, m, p, b):
        h = p.headers or {}
        if h.get("vhost") == run or h.get("vhost") is None:
            events.append((m.routing_key, {k: (v.decode() if isinstance(v, bytes) else v) for k, v in h.items() if k in ("vhost", "name", "user", "reason", "connection_name", "number", "queue", "consumer_tag", "source_name", "destination_name", "routing_key")}))
    ch.basic_consume(q, cb, auto_ack=True)
    t = time.time()
    while time.time() - t < 14:
        c.process_data_events(0.2)
    c.close()
th = threading.Thread(target=listen); th.start(); time.sleep(1)

cred = pika.PlainCredentials(run, "pw")
c = pika.BlockingConnection(pika.ConnectionParameters("localhost", virtual_host=run, credentials=cred))
ch = c.channel()
ch.exchange_declare("orders", "topic"); ch.queue_declare("billing", durable=True); ch.queue_bind("billing", "orders", "order.#")
ch.basic_publish("orders", "order.created", b"x")
try:
    ch.queue_declare("billing", durable=True, arguments={"x-max-length": 3})
except Exception as e:
    print("channel error:", e)
c.close()

# consumer-timeout via policy
print("policy consumer-timeout", requests.put(f"{API}/policies/{run}/ct", auth=A, json={"pattern": "^slow$", "definition": {"consumer-timeout": 3000}, "apply-to": "queues"}).status_code)
c = pika.BlockingConnection(pika.ConnectionParameters("localhost", virtual_host=run, credentials=cred))
ch = c.channel(); ch.queue_declare("slow", durable=True); ch.basic_publish("", "slow", b"s")
got = []
ch.basic_consume("slow", lambda c_, m, p, b: got.append(m.delivery_tag))
t = time.time(); err = None
try:
    while time.time() - t < 8:
        c.process_data_events(0.5)
except Exception as e:
    err = e
print("consumer-timeout policy: delivered", len(got), "after", round(time.time() - t, 1), "s ->", err)
th.join()
print("events:")
for k, h in events:
    print(" ", k, h)
vh = requests.get(f"{API}/vhosts/{run}", auth=A).json()
print("vhost message_stats:", vh.get("message_stats"))
m = requests.get("http://localhost:15692/metrics/per-object").text
print([l for l in m.splitlines() if l.startswith("rabbitmq_queue_messages_ready{") and run in l][:2])
print([l for l in m.splitlines() if l.startswith("rabbitmq_channel_messages_published_total{")][:2])
requests.delete(f"{API}/vhosts/{run}", auth=A); requests.delete(f"{API}/users/{run}", auth=A)
