"""ACLs, reliable queues and client-side failover (MultiDBClient) on Redis 8.2.13 + redis-py 8.2.0."""

import logging
import time
import warnings

import redis
from redis.multidb.client import MultiDBClient
from redis.multidb.config import DatabaseConfig, MultiDbConfig
from _lab import LabThread, port, show

warnings.simplefilter("ignore")
logging.disable(logging.CRITICAL)

lt = LabThread()
sb, st = lt.sandbox({"topology": "standalone"})
P = dict(host=st["host"], port=port(st, "redis"), decode_responses=True)
admin = redis.Redis(**P, password=sb.password)

# --- ACLs: a per-application user limited to its own keys and commands
admin.acl_setuser("gigtix-web", enabled=True, passwords=["+s3cret"], keys=["cache:*", "session:*"],
                  commands=["+get", "+set", "+del", "+expire"])
web = redis.Redis(**P, username="gigtix-web", password="s3cret")
show("gigtix-web SET cache:home", web.set("cache:home", "<html>"))
for label, fn in [("gigtix-web GET orders:1 (key outside its pattern)", lambda: web.get("orders:1")),
                  ("gigtix-web FLUSHALL", lambda: web.flushall())]:
    try:
        fn()
        show(label, "allowed")
    except redis.exceptions.NoPermissionError as e:
        show(label, f"NoPermissionError: {str(e)[:70]}")
try:
    redis.Redis(**P, username="gigtix-web", password="wrong").ping()
except redis.exceptions.AuthenticationError as e:
    show("wrong password", f"{type(e).__name__}: {e}")
try:
    redis.Redis(**P).ping()
except redis.exceptions.AuthenticationError as e:
    show("no password at all", f"{type(e).__name__}: {e}")

# --- queues: RPOP loses the job if the worker dies; LMOVE keeps it in a processing list
admin.delete("jobs", "jobs:processing")
admin.rpush("jobs", "email:1", "email:2")
job = admin.rpop("jobs")  # the worker crashes here, before it finishes
show("after RPOP and a crash: jobs / processing", (admin.lrange("jobs", 0, -1), admin.lrange("jobs:processing", 0, -1)))
job = admin.lmove("jobs", "jobs:processing", "RIGHT", "LEFT")  # the worker crashes here too
show("after LMOVE and a crash: jobs / processing (the job can be recovered)", (admin.lrange("jobs", 0, -1), admin.lrange("jobs:processing", 0, -1)))
lt.destroy(sb)

# --- client-side failover between two sites with MultiDBClient (experimental in redis-py 8.2)
sb, st = lt.sandbox({"topology": "sites", "sites": {"mode": "replica", "delay_ms": 50}})
P = dict(host=st["host"], password=sb.password, decode_responses=True, socket_timeout=0.3, socket_connect_timeout=0.3)
cfg = MultiDbConfig(
    databases_config=[
        DatabaseConfig(weight=1.0, client_kwargs={**P, "port": port(st, "site-a")}),
        DatabaseConfig(weight=0.5, client_kwargs={**P, "port": port(st, "site-b")}),
    ],
    health_check_interval=0.5,
)
client = MultiDBClient(cfg)
for i in range(100):
    client.set(f"order:{i}", "paid")
show("MultiDBClient writes before the outage go to", client.execute_command("CONFIG", "GET", "port"))
lt.op(sb, "kill", node="site-a")
t0 = time.perf_counter()
errors, first_ok, promoted = [], None, None
while time.perf_counter() - t0 < 8 and first_ok is None:
    if promoted is None and time.perf_counter() - t0 > 3:
        lt.op(sb, "failover", node="site-b")  # someone promotes site-b by hand
        promoted = time.perf_counter() - t0
    try:
        client.set("order:after", "paid")
        first_ok = time.perf_counter() - t0
    except Exception as e:  # noqa: BLE001
        errors.append(type(e).__name__)
    time.sleep(0.05)
show("errors the application saw after site-a died (client already switched to site-b)", sorted(set(errors)) or "none")
show("site-b promoted at, seconds", round(promoted, 2) if promoted else None)
show("first successful write after site-a died, seconds", round(first_ok, 2) if first_ok else None)
b = redis.Redis(**{**P, "port": port(st, "site-b")})
show("site-b role at the end", b.info("replication")["role"])
show("orders written before the outage present on site-b", sum(1 for i in range(100) if b.exists(f"order:{i}")))
client.close()
lt.destroy(sb)
