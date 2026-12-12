"""Node failure: unmirrored classic queue vs mirrored (ha-mode exactly 2) on 3.13."""
import time, requests, pika, subprocess, sys
API = "http://localhost:15672/api"; AUTH = ("guest", "guest")
PORT = {"rmq1": 5672, "rmq2": 5673, "rmq3": 5674}
def conn(node="rmq1"):
    return pika.BlockingConnection(pika.ConnectionParameters("localhost", PORT[node], blocked_connection_timeout=5, socket_timeout=5))
def dc(*a):
    r = subprocess.run(["docker", "compose", "-f", "/home/user/rabbitmq-lab/deploy/cluster/compose.yaml", *a], capture_output=True, text=True)
    return (r.stdout + r.stderr).strip().splitlines()[-1:]
def qi(name):
    return requests.get(f"{API}/queues/%2F/{name}", auth=AUTH).json()
def p(*a): print(*a, flush=True)
def wait_running(name, t=60):
    for _ in range(t // 2):
        r = qi(name)
        if r.get("state") == "running":
            return r
        time.sleep(2)
    return qi(name)
what = sys.argv[1]

if what == "plain":
    p("=== unmirrored classic queue, home node stopped")
    c = conn("rmq2"); ch = c.channel(); ch.confirm_delivery()
    ch.queue_delete("plain.q"); ch.queue_declare("plain.q", durable=True)
    ch.queue_delete("plain.transient"); ch.queue_declare("plain.transient", durable=False)
    for i in range(5):
        ch.basic_publish("", "plain.q", b"p", pika.BasicProperties(delivery_mode=2))
        ch.basic_publish("", "plain.q", b"t", pika.BasicProperties(delivery_mode=1))
    c.close(); time.sleep(1)
    p("home node:", qi("plain.q")["node"], "messages:", qi("plain.q").get("messages"))
    p(dc("stop", "rmq2"))
    time.sleep(3)
    c = conn("rmq1"); ch = c.channel(); ch.confirm_delivery()
    try:
        ch.basic_publish("", "plain.q", b"while-down", pika.BasicProperties(delivery_mode=2), mandatory=True); p("publish while down: confirmed?!")
    except Exception as e:
        p("publish while down:", type(e).__name__, str(e)[:200])
    ch = c.channel()
    try:
        ch.queue_declare("plain.q", durable=True); p("declare while down: ok")
    except Exception as e:
        p("declare while down:", str(e)[:200]); ch = c.channel()
    try:
        ch.basic_consume("plain.q", lambda *a: None); p("consume while down: ok")
    except Exception as e:
        p("consume while down:", str(e)[:200])
    r = qi("plain.q"); p("API state:", r.get("state"))
    p("transient queue while down:", requests.get(f"{API}/queues/%2F/plain.transient", auth=AUTH).status_code)
    c.close()
    p(dc("start", "rmq2"))
    r = wait_running("plain.q")
    p("after restart state", r.get("state"), "messages", r.get("messages"), "(5 persistent + 5 transient published)")
    p("transient queue after restart:", requests.get(f"{API}/queues/%2F/plain.transient", auth=AUTH).status_code)

if what == "mirror":
    p("=== mirrored: ha-mode exactly 2, automatic sync")
    requests.put(f"{API}/policies/%2F/ha-two", auth=AUTH, json={"pattern": "^mq\\.", "definition": {"ha-mode": "exactly", "ha-params": 2, "ha-sync-mode": "automatic"}, "apply-to": "queues", "priority": 1})
    c = conn("rmq2"); ch = c.channel(); ch.confirm_delivery()
    ch.queue_delete("mq.orders"); ch.queue_declare("mq.orders", durable=True)
    for i in range(1000):
        ch.basic_publish("", "mq.orders", str(i).encode(), pika.BasicProperties(delivery_mode=2))
    c.close(); time.sleep(6)
    r = qi("mq.orders")
    p("leader:", r["node"], "mirrors:", r.get("slave_nodes"), "synced:", r.get("synchronised_slave_nodes"), "messages", r.get("messages"))
    leader = r["node"].split("@")[1]
    p("killing leader (docker kill, unclean):", dc("kill", leader))
    time.sleep(5)
    r = qi("mq.orders")
    p("after kill: leader", r.get("node"), "state", r.get("state"), "messages", r.get("messages"), "mirrors", r.get("slave_nodes"))
    p(dc("start", leader))
    time.sleep(25)
    r = qi("mq.orders")
    p("after rejoin: leader", r.get("node"), "mirrors", r.get("slave_nodes"), "synced", r.get("synchronised_slave_nodes"))

    p("\n=== manual sync: a rejoined mirror starts empty and stays unsynchronised")
    requests.put(f"{API}/policies/%2F/ha-two", auth=AUTH, json={"pattern": "^mq\\.", "definition": {"ha-mode": "exactly", "ha-params": 2, "ha-sync-mode": "manual"}, "apply-to": "queues", "priority": 1})
    time.sleep(3)
    r = qi("mq.orders"); mirror = [n for n in r.get("slave_nodes", [])]
    p("leader", r["node"], "mirrors", mirror, "synced", r.get("synchronised_slave_nodes"))
    if mirror:
        m = mirror[0].split("@")[1]
        p("restart mirror", m, dc("restart", m)); time.sleep(25)
        r = qi("mq.orders")
        p("mirror back: mirrors", r.get("slave_nodes"), "synced", r.get("synchronised_slave_nodes"))
        leader = r["node"].split("@")[1]
        p("now stop the leader CLEANLY (rabbitmqctl stop_app); ha-promote-on-shutdown defaults to when-synced")
        p(dc("exec", "-T", leader, "rabbitmqctl", "stop_app"))
        time.sleep(5)
        r = qi("mq.orders")
        p("after clean leader stop: state", r.get("state"), "leader", r.get("node"), "messages", r.get("messages"))
        p(dc("exec", "-T", leader, "rabbitmqctl", "start_app"))
        time.sleep(10)
        r = qi("mq.orders")
        p("leader back: state", r.get("state"), "node", r.get("node"), "messages", r.get("messages"))
