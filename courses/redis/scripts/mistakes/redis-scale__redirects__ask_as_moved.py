# expect: fail errors: 0
# treats ASK like MOVED: moves the slot in its map to the importing node, which answers MOVED back until the migration ends
import json
import os
import random
import time

import redis
from redis.crc import key_slot

pw = os.environ["REDIS_PASSWORD"]
seed = redis.Redis.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)
clients: dict[str, redis.Redis] = {}
slot_map: dict[int, str] = {}
seen = {"ask": 0, "moved": 0}


def node(addr: str) -> redis.Redis:
    if addr not in clients:
        host, port = addr.rsplit(":", 1)
        clients[addr] = redis.Redis(host=host, port=int(port), password=pw, decode_responses=True)
    return clients[addr]


def load_slots() -> None:
    for lo, hi, owner, *_ in seed.execute_command("CLUSTER", "SLOTS"):
        for s in range(lo, hi + 1):
            slot_map[s] = f"{owner[0]}:{owner[1]}"

def get(key: str):
    slot = key_slot(key.encode())
    for _ in range(3):
        try:
            return node(slot_map[slot]).get(key)
        except redis.exceptions.MovedError:
            seen["moved"] += 1
            load_slots()
        except redis.exceptions.AskError as e:
            # "the key is over there": remember the new owner, like MOVED
            seen["ask"] += 1
            slot_map[slot] = f"{e.host}:{e.port}"
    raise redis.RedisError("too many redirects")

load_slots()
rng = random.Random(7)
reads = errors = 0
end = time.time() + 7
while time.time() < end:
    try:
        if get(f"item:{{hot}}:{rng.randrange(200)}") is not None:
            reads += 1
        else:
            errors += 1
    except redis.RedisError:
        errors += 1
    time.sleep(0.01)

print(json.dumps({"reads": reads, "errors": errors, **seen}))
