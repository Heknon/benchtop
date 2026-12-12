# expect: pass
# valid alternative: a plain pool of 20 plus an asyncio.Semaphore(20) that queues requests in the app
import asyncio
import json
import os

import redis.asyncio as redis
from redis.exceptions import RedisError

stats = {"ok": 0, "failed": 0}
errors: dict[str, int] = {}


async def handle(r: redis.Redis, request: int) -> None:
    """One request: read the event, count the view."""
    try:
        await r.get(f"event:{request % 40}")
        await r.incr("views:total")
        stats["ok"] += 1
    except RedisError as e:
        stats["failed"] += 1
        errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1


async def main() -> None:
    # One pool for the whole process, sized to its share of the server's maxclients. When all
    # 20 connections are busy, a request waits up to 5 s for one instead of failing.
    pool = redis.ConnectionPool.from_url(os.environ["REDIS_URL"], max_connections=20, decode_responses=True)
    r = redis.Redis(connection_pool=pool)
    gate = asyncio.Semaphore(20)  # never more requests in flight than connections

    async def gated(i: int) -> None:
        async with gate:
            await handle(r, i)

    await asyncio.gather(*(gated(i) for i in range(200)))  # 200 requests in flight at once
    await r.aclose()
    await pool.disconnect()


asyncio.run(main())
print("errors:", errors or "none")
print(json.dumps(stats))
