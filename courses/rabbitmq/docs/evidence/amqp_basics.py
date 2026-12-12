"""Confirm basic broker behaviours the course will teach."""
import time, json, requests, pika

API = "http://localhost:15672/api"
AUTH = ("guest", "guest")


def conn(port=5672, **kw):
    return pika.BlockingConnection(pika.ConnectionParameters("localhost", port, **kw))


def q(name, vhost="%2F"):
    return requests.get(f"{API}/queues/{vhost}/{name}", auth=AUTH).json()


def section(t):
    print(f"\n=== {t}")


c = conn(); ch = c.channel()

section("unroutable, mandatory=false is silently dropped; mandatory=true returns")
ch.exchange_declare("exp.direct", "direct")
returned = []
ch.add_on_return_callback(lambda *a: returned.append(a[2].reply_text if hasattr(a[2], 'reply_text') else a))
ch.confirm_delivery()
ch.basic_publish("exp.direct", "nowhere", b"x")
print("published unroutable without mandatory: no error")
try:
    ch.basic_publish("exp.direct", "nowhere", b"x", mandatory=True)
except pika.exceptions.UnroutableError as e:
    print("mandatory=True ->", type(e).__name__, e.messages[0].method.reply_code, e.messages[0].method.reply_text)

section("publishing to a missing exchange closes the channel")
try:
    ch.basic_publish("does.not.exist", "k", b"x")
except Exception as e:
    print(type(e).__name__, e)
ch = c.channel()

section("redeclare with different args -> PRECONDITION_FAILED closes channel")
ch.queue_declare("exp.args", durable=True)
try:
    ch.queue_declare("exp.args", durable=True, arguments={"x-max-length": 10})
except Exception as e:
    print(type(e).__name__, e)
ch = c.channel()

section("default queue type and properties")
ch.queue_declare("exp.default", durable=True)
info = q("exp.default")
print("type:", info.get("type"), "node:", info.get("node"), "args:", info.get("arguments"))

section("x-queue-mode lazy accepted? (CQv2 ignores it)")
try:
    ch.queue_declare("exp.lazy", durable=True, arguments={"x-queue-mode": "lazy"})
    print("accepted; reported:", q("exp.lazy").get("arguments"))
except Exception as e:
    print("rejected:", e); ch = c.channel()

section("classic mirrored queue policy (ha-mode) in 4.x")
r = requests.put(f"{API}/policies/%2F/ha-test", auth=AUTH, json={"pattern": "^ha\\.", "definition": {"ha-mode": "all"}, "apply-to": "queues"})
print(r.status_code, r.text[:200])

section("prefetch: unacked accumulate up to prefetch; rest stay ready")
ch.queue_declare("exp.prefetch", durable=True)
ch.queue_purge("exp.prefetch")
for i in range(50):
    ch.basic_publish("", "exp.prefetch", str(i).encode(), pika.BasicProperties(delivery_mode=2))
c2 = conn(); ch2 = c2.channel(); ch2.basic_qos(prefetch_count=10)
got = []
ch2.basic_consume("exp.prefetch", lambda c_, m, p, b: got.append(m.delivery_tag))
for _ in range(10):
    c2.process_data_events(0.2)
time.sleep(6)  # management stats interval 5s
info = q("exp.prefetch")
print("delivered to client:", len(got), "ready:", info.get("messages_ready"), "unacked:", info.get("messages_unacknowledged"))
print("closing consumer connection without acking...")
c2.close(); time.sleep(6)
info = q("exp.prefetch")
print("after close ready:", info.get("messages_ready"), "unacked:", info.get("messages_unacknowledged"))
m, p, b = ch.basic_get("exp.prefetch", auto_ack=True)
print("first msg redelivered flag:", m.redelivered, "body", b)

section("no prefetch (0 = unlimited): consumer takes everything")
c3 = conn(); ch3 = c3.channel()
got3 = []
ch3.basic_consume("exp.prefetch", lambda c_, m, p, b: got3.append(1))
for _ in range(10):
    c3.process_data_events(0.2)
print("unlimited prefetch consumer received:", len(got3), "of 49")
c3.close()

section("poison message: nack requeue=true loops forever on classic queue")
ch.queue_declare("exp.poison", durable=True); ch.queue_purge("exp.poison")
ch.basic_publish("", "exp.poison", b"poison")
c4 = conn(); ch4 = c4.channel(); ch4.basic_qos(prefetch_count=1)
n = [0]
def bad(c_, m, p, b):
    n[0] += 1
    c_.basic_nack(m.delivery_tag, requeue=True)
ch4.basic_consume("exp.poison", bad)
t = time.time()
while time.time() - t < 3:
    c4.process_data_events(0.1)
print(f"one message delivered {n[0]} times in 3 s")
c4.close()

section("x-delivery-limit on classic queue?")
try:
    ch.queue_declare("exp.dl", durable=True, arguments={"x-delivery-limit": 3})
    print("accepted (classic ignores?)", q("exp.dl").get("arguments"))
except Exception as e:
    print("rejected:", e); ch = c.channel()

section("DLX + TTL + max-length overflow")
ch.exchange_declare("exp.dlx", "fanout")
ch.queue_declare("exp.dead", durable=True); ch.queue_purge("exp.dead")
ch.queue_bind("exp.dead", "exp.dlx")
ch.queue_declare("exp.ttl", durable=True, arguments={"x-message-ttl": 500, "x-dead-letter-exchange": "exp.dlx"})
ch.basic_publish("", "exp.ttl", b"expires")
time.sleep(1.5)
m, p, b = ch.basic_get("exp.dead", auto_ack=True)
print("dead-lettered:", b, "x-death:", json.dumps(p.headers.get("x-death"), default=str)[:300])
ch.queue_declare("exp.maxlen", durable=True, arguments={"x-max-length": 3, "x-dead-letter-exchange": "exp.dlx"})
ch.queue_purge("exp.maxlen")
for i in range(5):
    ch.basic_publish("", "exp.maxlen", str(i).encode())
time.sleep(0.5)
print("drop-head: queue keeps", [ch.basic_get("exp.maxlen", auto_ack=True)[2] for _ in range(3)])
print("dead count", ch.queue_declare("exp.dead", passive=True).method.message_count)
ch.queue_declare("exp.reject", durable=True, arguments={"x-max-length": 3, "x-overflow": "reject-publish"})
ch.queue_purge("exp.reject")
res = []
for i in range(5):
    try:
        ch.basic_publish("", "exp.reject", str(i).encode()); res.append("ack")
    except pika.exceptions.NackError:
        res.append("nack")
print("reject-publish with confirms:", res)

section("defaults: consumer_timeout, max_message_size, channel_max, frame_max")
r = requests.get(f"{API}/overview", auth=AUTH).json()
print("version", r["rabbitmq_version"], "erlang", r["erlang_version"])
out = c.server_properties if hasattr(c, 'server_properties') else None
print("negotiated channel_max", c._impl.params.channel_max, "frame_max", c._impl.params.frame_max, "heartbeat", c._impl.params.heartbeat)
c.close()
