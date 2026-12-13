# expect: fail 40 `booked|booked exactly once|no seat was booked twice
# takes the hold on both sites (a two-node Redlock) and books only if both granted it: when the offices race, each wins one site and nobody books the seat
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
    local, remote = site[mine], site[other[mine]]
    start.wait()
    for seat in range(1, SEATS + 1):
        key = f"seat:{seat}"
        got_local = local.set(key, name, nx=True, px=30000)
        got_remote = got_local and remote.set(key, name, nx=True, px=30000)
        if got_local and got_remote:
            local.set(f"booked:{name}:{seat}", "1")
            booked[name].add(seat)
        elif got_local:
            local.delete(key)  # release the half we got


threads = [threading.Thread(target=box_office, args=(n,)) for n in offices]
for t in threads:
    t.start()
for t in threads:
    t.join()

double = len(booked["office-a"] & booked["office-b"])
print(json.dumps({"a": len(booked["office-a"]), "b": len(booked["office-b"]), "double": double}))
