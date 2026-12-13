# expect: fail can't even connect
# lists the app's commands but not CLIENT SETNAME/SETINFO, which redis-py sends right after AUTH
import os
import secrets

import redis

admin = redis.Redis.from_url(os.environ["REDIS_URL"], decode_responses=True)

# --- The web app's own user: its key families, and only the commands it needs.
password = secrets.token_urlsafe(24)
admin.acl_setuser(
    "gigtix-web",
    enabled=True,
    reset_passwords=True,
    passwords=[f"+{password}"],
    keys=["cache:*", "session:*"],
    # the commands it uses, and what redis-py sends when it connects (CLIENT SETNAME, SETINFO)
    commands=["+get", "+set", "+del", "+expire", "+ttl", "+exists", "+ping"],
)

# --- The web app connects as that user (in production, the password comes from a secret).
web = redis.Redis(host=os.environ["REDIS_HOST"], port=int(os.environ["REDIS_PORT"]), username="gigtix-web",
                  password=password, client_name="gigtix-web", decode_responses=True)

# --- Its job: cache pages and keep sessions.
web.set("cache:event:42", "<html>Night Shift</html>", ex=300)
web.set("session:9f2c", '{"user": 1042}', ex=1800)
print("page:", web.get("cache:event:42"), "| session:", web.get("session:9f2c"))
web.delete("cache:event:42")

# --- What it must not be able to do, even if its code or its password goes astray.
for label, attempt in [
    ("read an order", lambda: web.get("orders:1")),
    ("flush everything", lambda: web.flushall()),
    ("change the server's configuration", lambda: web.config_set("maxmemory", "1gb")),
]:
    try:
        attempt()
        print(f"{label}: ALLOWED")
    except redis.exceptions.NoPermissionError as e:
        print(f"{label}: refused ({e})")

print("orders still there:", admin.exists(*[f"orders:{i}" for i in range(20)]))
