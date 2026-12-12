# expect: fail no MOVED replies
# keeps a plain client on one node and follows each MOVED reply by hand, so two thirds of the writes bounce first
import json
import os

import redis
from redis.crc import key_slot

url = os.environ["REDIS_CLUSTER_URL"]
pw = os.environ.get("REDIS_PASSWORD")
r = redis.Redis.from_url(url, decode_responses=True)
others: dict[str, redis.Redis] = {}

for i in range(1000):
    key = f"user:{i}"
    try:
        r.set(key, f"fan{i}")
    except redis.exceptions.MovedError as e:
        # "MOVED <slot> <host:port>": go where the node says
        addr = f"{e.host}:{e.port}"
        if addr not in others:
            host, port = addr.rsplit(":", 1)
            others[addr] = redis.Redis(host=host, port=int(port), password=pw, decode_responses=True)
        others[addr].set(key, f"fan{i}")

print(json.dumps({"slot": key_slot(b"user:42")}))
