# expect: fail slot
# routes correctly with RedisCluster but reports the slot computed with zlib.crc32 instead of CRC16
import json
import os
import zlib

from redis.cluster import RedisCluster

rc = RedisCluster.from_url(os.environ["REDIS_CLUSTER_URL"], decode_responses=True)

p = rc.pipeline()
for i in range(1000):
    p.set(f"user:{i}", f"fan{i}")
p.execute()

print(json.dumps({"slot": zlib.crc32(b"user:42") % 16384}))
