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
    # One client for the whole process. TODO: how many connections may its pool open, and
    # what happens to a request when they are all busy?
    r = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    await asyncio.gather(*(handle(r, i) for i in range(200)))  # 200 requests in flight at once
    await r.aclose()


asyncio.run(main())
print("errors:", errors or "none")
print(json.dumps(stats))
