import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor

import redis
import redis.asyncio as aioredis

URL = os.environ["REDIS_URL"]


# --- a threaded web app (Flask, Django): one call per request
def handle_request(request_id: int) -> str | None:
    # TODO: don't build a client for every request
    r = redis.Redis.from_url(URL, decode_responses=True)
    r.incr("page:views")
    return r.hget(f"event:{request_id % 5}", "name")


# --- an asyncio web app (FastAPI, aiohttp)
async def handle_request_async(request_id: int) -> str | None:
    # TODO: same here, with the asyncio client
    r = aioredis.Redis.from_url(URL, decode_responses=True)
    await r.incr("page:views")
    return await r.hget(f"event:{request_id % 5}", "name")


# --- the "servers": 50 requests each, 4 at a time (leave this part as it is)
def serve_threaded() -> list:
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(handle_request, range(50)))


async def serve_async() -> list:
    gate = asyncio.Semaphore(4)

    async def one(i):
        async with gate:
            return await handle_request_async(i)

    return await asyncio.gather(*(one(i) for i in range(50)))


names = serve_threaded() + asyncio.run(serve_async())
print(json.dumps({"served": len(names), "missing": sum(n is None for n in names)}))
