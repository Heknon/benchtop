import json
import os
import random
import time

import redis
from redis.crc import key_slot

# A home-made cluster client: it loads the slot map once and sends each GET to the
# node that owns the key's slot.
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
    slot = key_slot(key.encode())  # CRC16(key) mod 16384, as the server computes it
    # TODO: an ASK reply (redis.exceptions.AskError) is not handled. What does it ask for?
    try:
        return node(slot_map[slot]).get(key)
    except redis.exceptions.MovedError:
        # The slot has a new owner for good: reload the map and go there.
        seen["moved"] += 1
        load_slots()
        return node(slot_map[slot]).get(key)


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
    except redis.RedisError as e:
        errors += 1
        if errors == 1:
            print(f"{type(e).__name__}: {e}")
    time.sleep(0.01)

print(json.dumps({"reads": reads, "errors": errors, **seen}))
