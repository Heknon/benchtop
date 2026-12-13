# expect: fail booked exactly once|no seat was booked twice
# gives each site its own lock key (seat:N:a, seat:N:b), the per-site-key trick from counters: no conflicts, and no mutual exclusion either
import json
import os
import threading

import redis

SEATS = 40
site = {
    "a": redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True),
    "b": redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True),
}
offices = {"office-a": "a", "office-b": "b"}
other = {"a": "b", "b": "a"}
booked: dict[str, set[int]] = {name: set() for name in offices}
start = threading.Barrier(len(offices))


def box_office(name: str) -> None:
    mine = offices[name]
    local = site[mine]
    start.wait()
    for seat in range(1, SEATS + 1):
        if local.set(f"seat:{seat}:{mine}", name, nx=True, px=30000):
            local.set(f"booked:{name}:{seat}", "1")
            booked[name].add(seat)


threads = [threading.Thread(target=box_office, args=(n,)) for n in offices]
for t in threads:
    t.start()
for t in threads:
    t.join()

double = len(booked["office-a"] & booked["office-b"])
print(json.dumps({"a": len(booked["office-a"]), "b": len(booked["office-b"]), "double": double}))
