# expect: pass
# valid alternative: seats 1-20 have site A as their home and 21-40 site B (ranges instead of even/odd), holds always taken on the home site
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


def home(seat: int) -> redis.Redis:
    return site["a"] if seat <= SEATS // 2 else site["b"]


def box_office(name: str) -> None:
    local = site[offices[name]]
    start.wait()
    for seat in range(1, SEATS + 1):
        if home(seat).set(f"seat:{seat}", name, nx=True, px=30000):
            local.set(f"booked:{name}:{seat}", "1")
            booked[name].add(seat)


threads = [threading.Thread(target=box_office, args=(n,)) for n in offices]
for t in threads:
    t.start()
for t in threads:
    t.join()

double = len(booked["office-a"] & booked["office-b"])
print(json.dumps({"a": len(booked["office-a"]), "b": len(booked["office-b"]), "double": double}))
