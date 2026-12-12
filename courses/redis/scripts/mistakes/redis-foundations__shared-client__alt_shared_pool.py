# expect: pass
# Alternative: one explicit ConnectionPool per process; each request wraps it in a cheap Redis object.
import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor

import redis
import redis.asyncio as aioredis

URL = os.environ["REDIS_URL"]

# One client per process, created once. It owns a connection pool and is safe to share
# between threads: each command borrows a connection and gives it back.
pool = redis.ConnectionPool.from_url(URL, decode_responses=True, max_connections=8)
r = redis.Redis(connection_pool=pool)


# --- a threaded web app (Flask, Django): one call per request
def handle_request(request_id: int) -> str | None:
    client = redis.Redis(connection_pool=pool)  # no new connections: they come from the shared pool
    client.incr("page:views")
    return client.hget(f"event:{request_id % 5}", "name")


# --- an asyncio web app (FastAPI, aiohttp)
# The asyncio client belongs to one event loop: create it inside the loop, at startup.
ar: aioredis.Redis | None = None


async def handle_request_async(request_id: int) -> str | None:
    await ar.incr("page:views")
    return await ar.hget(f"event:{request_id % 5}", "name")


# --- the "servers": 50 requests each, 4 at a time (leave this part as it is)
def serve_threaded() -> list:
    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(handle_request, range(50)))


async def serve_async() -> list:
    global ar
    ar = aioredis.Redis.from_url(URL, decode_responses=True)  # app startup
    gate = asyncio.Semaphore(4)

    async def one(i):
        async with gate:
            return await handle_request_async(i)

    try:
        return await asyncio.gather(*(one(i) for i in range(50)))
    finally:
        await ar.aclose()  # app shutdown


names = serve_threaded() + asyncio.run(serve_async())
r.close()
print(json.dumps({"served": len(names), "missing": sum(n is None for n in names)}))
