# expect: fail still on after the restart
# turns on the AOF with CONFIG SET only, so the restarted server comes back without it
import json
import os
import time

import redis

r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True, socket_timeout=2, socket_connect_timeout=2)

# --- Persistence: an append-only file, flushed to the disk every second. CONFIG SET
# changes the running server; CONFIG REWRITE writes the change into its redis.conf, so
# the server reads it again when it restarts.
r.config_set("appendonly", "yes")
r.config_set("appendfsync", "everysec")

# --- Orders come in until the server goes away. An order counts once Redis has replied OK.
acknowledged = 0
while True:
    try:
        r.set(f"order:{acknowledged + 1}", json.dumps({"seats": 2, "total": 90}))
        acknowledged += 1
    except (redis.ConnectionError, redis.TimeoutError):
        break
    time.sleep(0.002)
print(f"the server went away after {acknowledged} acknowledged orders")

# --- Wait for it to come back, then count what it kept.
deadline = time.time() + 20
while True:
    try:
        r.ping()
        break
    except (redis.ConnectionError, redis.TimeoutError):
        if time.time() > deadline:
            raise
        time.sleep(0.2)
found = sum(1 for _ in r.scan_iter("order:*", count=1000))
print(f"after the restart: {found} orders, appendonly={r.config_get('appendonly')['appendonly']}")
print(json.dumps({"acknowledged": acknowledged, "after_restart": found}))
