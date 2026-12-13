import json
import os
import threading

import redis

SEATS = 40
sites = {
    "office-a": redis.Redis.from_url(os.environ["SITE_A_URL"], decode_responses=True),
    "office-b": redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True),
}
booked: dict[str, set[int]] = {name: set() for name in sites}
start = threading.Barrier(len(sites))


def box_office(name: str) -> None:
    r = sites[name]  # the office's own site
    # TODO: decide which site may grant each seat's hold, so only one site ever can.
    start.wait()
    for seat in range(1, SEATS + 1):
        if r.set(f"seat:{seat}", name, nx=True, px=30000):
            r.set(f"booked:{name}:{seat}", "1")
            booked[name].add(seat)


threads = [threading.Thread(target=box_office, args=(n,)) for n in sites]
for t in threads:
    t.start()
for t in threads:
    t.join()

double = len(booked["office-a"] & booked["office-b"])
print(json.dumps({"a": len(booked["office-a"]), "b": len(booked["office-b"]), "double": double}))
