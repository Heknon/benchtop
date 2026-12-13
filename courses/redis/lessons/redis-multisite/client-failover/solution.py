import json
import logging
import os
import time
import warnings

import redis
from redis.multidb.client import MultiDBClient
from redis.multidb.config import DatabaseConfig, MultiDbConfig

warnings.simplefilter("ignore")  # MultiDBClient is marked experimental in redis-py 8.2
logging.disable(logging.WARNING)

timeouts = {"socket_timeout": 0.3, "socket_connect_timeout": 0.3, "decode_responses": True}
client = MultiDBClient(MultiDbConfig(
    databases_config=[
        DatabaseConfig(from_url=os.environ["SITE_A_URL"], weight=1.0, client_kwargs=dict(timeouts)),
        DatabaseConfig(from_url=os.environ["SITE_B_URL"], weight=0.5, client_kwargs=dict(timeouts)),
    ],
    health_check_interval=0.5,  # PING both sites every 0.5 s (default 5 s)
    auto_fallback_interval=-1,  # never move back to site A by itself once site B is promoted
))

promoted = False


def promote_site_b() -> None:
    """The runbook step: site B stops following site A and accepts writes."""
    global promoted
    b = redis.Redis.from_url(os.environ["SITE_B_URL"], decode_responses=True, socket_timeout=1)
    if b.info("replication").get("master_link_status") == "down":  # site A really is gone
        b.replicaof("NO", "ONE")
        promoted = True
        print(f"promoted site B at {time.perf_counter() - t0:.2f} s")


acked, errors = 0, {}
t0 = time.perf_counter()
i = 0
while time.perf_counter() - t0 < 10:  # an order every 25 ms for 10 s
    for attempt in range(100):  # retry the same order id for up to ~5 s
        try:
            client.set(f"order:{i}", "paid")
            acked += 1
            break
        except redis.ReadOnlyError:
            errors["ReadOnlyError"] = errors.get("ReadOnlyError", 0) + 1
            if not promoted:
                promote_site_b()
        except (redis.ConnectionError, redis.TimeoutError) as e:
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
        except Exception as e:  # noqa: BLE001  (e.g. no healthy database for a moment)
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
        time.sleep(0.05)
    i += 1
    time.sleep(0.025)

client.close()
print(json.dumps({"acked": acked, "errors": errors, "promoted": promoted}))
