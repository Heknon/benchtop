"""Phase 3 spike: submit a learner program through the platform runner, observe it through the
command tap and Redis itself, inject a fault while it runs, see the evidence, reset, see it go."""

import asyncio

import redis
from _lab import LabThread, port, show

from benchtop.runner import execute_local  # noqa: E402  (_lab put server/ on sys.path)

FROM_URL = '''
import os, redis
r = redis.Redis.from_url(os.environ["REDIS_URL"], socket_timeout=0.2, decode_responses=True)
r.ping()
print("orders:count ->", r.incr("orders:count"))
'''
# The same program built with the Redis() constructor: redis-py 8.2.0 gives it Retry(10) by
# default, while from_url() connections get no retries (see the last lines of the output).
CONSTRUCTOR = FROM_URL.replace(
    'redis.Redis.from_url(os.environ["REDIS_URL"], ',
    'redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), password=os.environ["REDIS_PASSWORD"], ')

lt = LabThread()


async def run(code: str, env: dict) -> list[dict]:
    return [ev async for ev in execute_local(code, env, timeout=20, auto_instrument=False)]


def attempt(code: str, fault: bool) -> None:
    sb, st = lt.sandbox({"topology": "standalone"})
    url = f"redis://:{sb.password}@{st['host']}:{port(st, 'redis')}/0"
    if fault:  # the first INCRBY executes, but its reply is held 600 ms (a stall right after the write)
        lt.op(sb, "hold", node="redis", cmd="INCRBY", ms=600, count=1)
    events = asyncio.run(run(code, {"REDIS_URL": url, "REDIS_HOST": st["host"], "REDIS_PORT": str(port(st, "redis")), "REDIS_PASSWORD": sb.password}))
    out = [e["text"] for e in events if e["type"] == "output"]
    code = next(e["code"] for e in events if e["type"] == "exit")
    show("  program exit / last line", (code, out[-1] if out else None))
    incrs = [x for x in sb.records if x["cmd"] in ("INCR", "INCRBY")]
    show("  INCR commands in the tap (observable 1)", len(incrs))
    admin = redis.Redis(host="127.0.0.1", port=next(n["port"] for n in lt.call(sb.state())["admin"] if n["name"] == "redis"), password=sb.password, decode_responses=True)
    show("  orders:count in Redis (observable 2)", admin.get("orders:count"))
    lt.destroy(sb)


show("run 1: from_url client, with the fault", "")
attempt(FROM_URL, True)
show("run 2: Redis() client, with the fault", "")
attempt(CONSTRUCTOR, True)
show("reset (sandbox destroyed); run 3: Redis() client, no fault", "")
attempt(CONSTRUCTOR, False)
show("connection retries, Redis() / Redis.from_url()", (redis.Redis().connection_pool.make_connection().retry.get_retries(),
     redis.Redis.from_url("redis://localhost/0").connection_pool.make_connection().retry.get_retries()))
