"""Transactions, WATCH, Lua, Functions and locks on Redis 8.2.13 + redis-py 8.2.0."""

import threading
import time

import redis
from redis.exceptions import LockNotOwnedError
from _lab import LabThread, port, show

lt = LabThread()
sb, st = lt.sandbox({"topology": "standalone", "config": {"busy-reply-threshold": 1000}})
P = dict(host=st["host"], port=port(st, "redis"), password=sb.password, decode_responses=True)
r = redis.Redis(**P)

# --- MULTI/EXEC: a runtime error does not roll back the other commands
r.set("stock", 5)
r.set("name", "gig")
p = r.pipeline(transaction=True)
p.decr("stock")
p.incr("name")  # fails at EXEC time: not an integer
p.set("sold", 1)
res = p.execute(raise_on_error=False)
show("EXEC results with one failing command", [type(x).__name__ if isinstance(x, Exception) else x for x in res])
show("stock after EXEC (DECR applied despite the error)", r.get("stock"))
show("sold after EXEC", r.get("sold"))

# --- syntax error queued: the whole transaction is discarded
try:
    raw = redis.Redis(**P)
    pipe = raw.pipeline(transaction=True)
    pipe.execute_command("SET", "a")  # wrong number of args: rejected at queue time
    pipe.set("b", 1)
    pipe.execute()
except redis.ResponseError as e:
    show("queue-time error", str(e)[:80])
show("b after a transaction with a queue-time error", r.get("b"))

# --- WATCH: optimistic locking aborts when another client changes the key
r.set("seats", 10)
w = r.pipeline()
w.watch("seats")
left = int(w.get("seats"))
redis.Redis(**P).decr("seats")  # someone else books a seat meanwhile
w.multi()
w.set("seats", left - 1)
try:
    w.execute()
    show("WATCH", "executed")
except redis.WatchError:
    show("WATCH: EXEC after another client changed the key", "WatchError (transaction not applied)")
show("seats after aborted transaction", r.get("seats"))

# --- Lua: atomic check-and-set, NOSCRIPT after SCRIPT FLUSH, register_script recovers
script = "local v = tonumber(redis.call('GET', KEYS[1]) or '0') if v >= tonumber(ARGV[1]) then return redis.call('DECRBY', KEYS[1], ARGV[1]) end return -1"
sha = r.script_load(script)
show("EVALSHA take 3 of 9", r.evalsha(sha, 1, "seats", 3))
r.script_flush()
try:
    r.evalsha(sha, 1, "seats", 3)
except redis.exceptions.NoScriptError as e:
    show("EVALSHA after SCRIPT FLUSH", str(e)[:60])
take = r.register_script(script)
show("register_script after flush (falls back to EVAL)", take(keys=["seats"], args=[3]))

# --- A long script blocks everyone: BUSY for other clients after busy-reply-threshold
def long_script():
    try:
        redis.Redis(**P, socket_timeout=10).eval("local t = redis.call('TIME')[1] while tonumber(redis.call('TIME')[1]) - t < 3 do end return 1", 0)
    except Exception as e:
        show("long script ended with", type(e).__name__)


th = threading.Thread(target=long_script)
th.start()
time.sleep(1.5)
t = time.perf_counter()
try:
    redis.Redis(**P).get("seats")
except redis.ResponseError as e:
    show("other client during a 3 s script, after the 1 s threshold", str(e)[:70])
show("other client's answer came in ms", round((time.perf_counter() - t) * 1000))
redis.Redis(**P).script_kill() if False else None
th.join()

# --- Functions survive SCRIPT FLUSH and are named
r.function_load("#!lua name=gigs\nredis.register_function('take', function(keys, args) return redis.call('DECRBY', keys[1], args[1]) end)", replace=True)
r.script_flush()
show("FCALL take after SCRIPT FLUSH", r.fcall("take", 1, "seats", 1))

# --- Locks: releasing someone else's lock; expiry while still working
lock_a = r.lock("lock:seat:12", timeout=1)
show("A acquires", lock_a.acquire(blocking=False))
time.sleep(1.2)  # A's work outlives the lock's TTL
lock_b = r.lock("lock:seat:12", timeout=5)
show("B acquires after A's lock expired", lock_b.acquire(blocking=False))
try:
    lock_a.release()
except LockNotOwnedError as e:
    show("A releases with redis-py Lock", type(e).__name__)
show("lock still held by B", r.get("lock:seat:12") == lock_b.local.token.decode())

# The naive release (GET then DEL, or a plain DEL) deletes B's lock.
r.set("lock:seat:13", "token-b", px=5000)
mine = "token-a"
r.delete("lock:seat:13")  # what `finally: r.delete(lock)` does
show("naive DEL removed another holder's lock", r.get("lock:seat:13") is None)

# Fencing token: INCR gives a monotonically increasing number per acquisition.
show("fencing tokens", [r.incr("fence:seat:12") for _ in range(3)])
lt.destroy(sb)
