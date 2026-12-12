import os

import redis

# TODO: connect with REDIS_URL, returning str instead of bytes
r = redis.Redis.from_url(os.environ["REDIS_URL"])

# TODO: set greeting to "hello, redis", read it back and print it
# TODO: count visits up to 3 with INCR
# TODO: claim owner with SET NX: first "first", then try "second"
