import time, requests, pika, subprocess, sys
API = "http://localhost:15672/api"; AUTH = ("guest", "guest")
def conn(port=5672, **kw):
    return pika.BlockingConnection(pika.ConnectionParameters("localhost", port, **kw))
def dc(*a):
    return subprocess.run(["docker", "compose", "-f", "/home/user/rabbitmq-lab/deploy/cluster/compose.yaml", *a], capture_output=True, text=True)
def section(t): print(f"\n=== {t}", flush=True)

what = sys.argv[1]
c = conn(); ch = c.channel()

if what == "reject":
    section("reject-publish")
    ch.queue_delete("exp.reject2")
    ch.queue_declare("exp.reject2", durable=True, arguments={"x-max-length": 3, "x-overflow": "reject-publish"})
    ch.confirm_delivery()
    res = []
    for i in range(5):
        try:
            ch.basic_publish("", "exp.reject2", str(i).encode()); res.append("ack")
        except pika.exceptions.NackError:
            res.append("nack")
    print(res, "count", ch.queue_declare("exp.reject2", passive=True).method.message_count)

if what == "nodedown":
    section("classic queue whose node is down")
    c2 = conn(5673); ch2 = c2.channel()
    ch2.queue_declare("exp.on2", durable=True); ch2.queue_purge("exp.on2")
    ch2.queue_declare("exp.on2.transient", durable=False)
    ch2.confirm_delivery()
    for i in range(5):
        ch2.basic_publish("", "exp.on2", b"p", pika.BasicProperties(delivery_mode=2))
        ch2.basic_publish("", "exp.on2", b"t", pika.BasicProperties(delivery_mode=1))
    c2.close()
    print("queue node:", requests.get(f"{API}/queues/%2F/exp.on2", auth=AUTH).json()["node"])
    print(dc("stop", "rmq2").stderr.strip().splitlines()[-1])
    time.sleep(3)
    ch.confirm_delivery()
    try:
        ch.basic_publish("", "exp.on2", b"while-down", mandatory=True)
        print("publish while home node down: confirmed")
    except Exception as e:
        print("publish while down:", type(e).__name__, e)
    ch = c.channel()
    try:
        ch.queue_declare("exp.on2", durable=True); print("declare ok")
    except Exception as e:
        print("declare while down:", e); ch = c.channel()
    try:
        ch.basic_consume("exp.on2", lambda *a: None); print("consume ok")
    except Exception as e:
        print("consume while down:", e); ch = c.channel()
    print("API state:", requests.get(f"{API}/queues/%2F/exp.on2", auth=AUTH).json().get("state"))
    print("transient queue listed:", requests.get(f"{API}/queues/%2F/exp.on2.transient", auth=AUTH).status_code)
    print(dc("start", "rmq2").stderr.strip().splitlines()[-1])
    for _ in range(30):
        time.sleep(2)
        r = requests.get(f"{API}/queues/%2F/exp.on2", auth=AUTH).json()
        if r.get("state") == "running":
            break
    print("after restart: state", r.get("state"), "messages", r.get("messages"), "(published 5 persistent + 5 transient)")
    print("transient queue after restart:", requests.get(f"{API}/queues/%2F/exp.on2.transient", auth=AUTH).status_code)

if what == "alarm":
    section("memory alarm blocks publishers, consumers keep going")
    blocked = []
    c3 = conn(5674); c3.add_on_connection_blocked_callback(lambda *a: blocked.append(time.time()))
    ch3 = c3.channel(); ch3.queue_declare("exp.alarm", durable=True)
    print(dc("exec", "-T", "rmq3", "rabbitmqctl", "set_vm_memory_high_watermark", "0.0001").stdout.strip()[-80:])
    time.sleep(4)
    print("alarms:", requests.get(f"{API}/health/checks/alarms", auth=AUTH).json())
    t = time.time()
    try:
        ch3.basic_publish("", "exp.alarm", b"x"); c3.process_data_events(3)
        print("publish returned after", round(time.time() - t, 1), "s; blocked callback fired:", bool(blocked))
    except Exception as e:
        print("publish:", e)
    conns = requests.get(f"{API}/connections", auth=AUTH).json()
    print("connection states:", sorted({x.get("state") for x in conns}))
    # alarm on rmq3 affects publishers on rmq1 too
    blocked1 = []
    c.add_on_connection_blocked_callback(lambda *a: blocked1.append(1))
    ch.basic_publish("", "exp.alarm", b"y"); c.process_data_events(2)
    print("publisher on rmq1 blocked by rmq3's alarm:", bool(blocked1))
    m = ch.basic_get("exp.alarm", auto_ack=True)
    print("consumer can still get while alarmed:", m[0] is not None)
    print(dc("exec", "-T", "rmq3", "rabbitmqctl", "set_vm_memory_high_watermark", "0.6").stdout.strip()[-60:])

if what == "timeout":
    section("consumer_timeout")
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, consumer_timeout).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, max_message_size).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, default_queue_type).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, classic_queue_default_version).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, queue_index_embed_msgs_below).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "application:get_env(rabbit, credit_flow_default_credit).").stdout.strip())
    print(dc("exec", "-T", "rmq1", "rabbitmqctl", "eval", "rabbit_khepri:is_enabled().").stdout.strip())
c.close()
