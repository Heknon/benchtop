# expect: fail refused only a few writes|Orders were written to site B
# builds the MultiDBClient and expects it to handle everything: it moves to site B, which is still a replica, and every write is refused
import json
import logging
import os
import time
import warnings

import redis
from redis.multidb.client import MultiDBClient
from redis.multidb.config import DatabaseConfig, MultiDbConfig

warnings.simplefilter("ignore")
logging.disable(logging.WARNING)

timeouts = {"socket_timeout": 0.3, "socket_connect_timeout": 0.3, "decode_responses": True}
client = MultiDBClient(MultiDbConfig(
    databases_config=[
        DatabaseConfig(from_url=os.environ["SITE_A_URL"], weight=1.0, client_kwargs=dict(timeouts)),
        DatabaseConfig(from_url=os.environ["SITE_B_URL"], weight=0.5, client_kwargs=dict(timeouts)),
    ],
    health_check_interval=0.5,
    auto_fallback_interval=-1,
))


acked, errors = 0, {}
t0 = time.perf_counter()
i = 0
while time.perf_counter() - t0 < 10:
    for attempt in range(100):
        try:
            client.set(f"order:{i}", "paid")
            acked += 1
            break
        except Exception as e:  # noqa: BLE001
            errors[type(e).__name__] = errors.get(type(e).__name__, 0) + 1
        time.sleep(0.05)
    i += 1
    time.sleep(0.025)

client.close()
print(json.dumps({"acked": acked, "errors": errors}))
