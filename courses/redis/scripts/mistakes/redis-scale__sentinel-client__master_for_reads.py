# expect: fail All 300 reads went to a replica
# discovers through Sentinel but uses master_for for the reads too, so the replicas serve nothing
import json
import os
import random

from redis.sentinel import Sentinel

pw = os.environ["REDIS_PASSWORD"]
name = os.environ["SENTINEL_MASTER"]
hosts = [h.rsplit(":", 1) for h in os.environ["SENTINELS"].split(",")]
sentinel = Sentinel([(h, int(p)) for h, p in hosts], sentinel_kwargs={"password": pw}, socket_timeout=0.5)

primary = sentinel.master_for(name, password=pw, socket_timeout=0.5, decode_responses=True)
replica = sentinel.master_for(name, password=pw, socket_timeout=0.5, decode_responses=True)

rng = random.Random(7)
for i in range(300):
    primary.set(f"event:{i}", f"show {i}")
for _ in range(300):
    replica.get(f"event:{rng.randrange(300)}")

host, port = sentinel.discover_master(name)
print(json.dumps({"primary": f"{host}:{port}", "replicas": len(sentinel.discover_slaves(name))}))
