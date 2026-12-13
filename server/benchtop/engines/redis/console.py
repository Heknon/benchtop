"""A read-only, redis-cli-style console for incidents.

Learners investigate gigtix's Redis with real commands, but only ones that read and are
cheap enough not to become the incident: no KEYS, no FLUSH, no CONFIG SET, no DEBUG.
gigtix serves it (``POST /console``) against its own primary, Sentinels and replica;
the engine proxies the lesson's console to it. Output is formatted like redis-cli.
"""

from __future__ import annotations

import shlex
from typing import Any

#: command -> allowed subcommands (None: any arguments).
ALLOWED: dict[str, set[str] | None] = {
    "GET": None, "MGET": None, "TTL": None, "PTTL": None, "TYPE": None, "EXISTS": None, "STRLEN": None,
    "HGET": None, "HMGET": None, "HLEN": None, "HSCAN": None, "HTTL": None, "HEXISTS": None,
    "LLEN": None, "LRANGE": None, "LINDEX": None,
    "SCARD": None, "SISMEMBER": None, "SSCAN": None,
    "ZCARD": None, "ZRANGE": None, "ZSCORE": None, "ZRANK": None, "ZREVRANK": None,
    "XLEN": None, "XRANGE": None, "XREVRANGE": None, "XPENDING": None, "XINFO": {"STREAM", "GROUPS", "CONSUMERS"},
    "SCAN": None, "DBSIZE": None, "INFO": None, "ROLE": None, "PING": None, "TIME": None,
    "CONFIG": {"GET"}, "SLOWLOG": {"GET", "LEN"}, "LATENCY": {"LATEST", "HISTORY", "DOCTOR"},
    "MEMORY": {"USAGE", "STATS", "DOCTOR"}, "OBJECT": {"ENCODING", "FREQ", "IDLETIME"},
    "CLIENT": {"LIST", "INFO"}, "COMMAND": {"COUNT", "DOCS", "INFO"},
    "SENTINEL": {"MASTERS", "MASTER", "REPLICAS", "SLAVES", "SENTINELS", "GET-MASTER-ADDR-BY-NAME"},
    "JSON.GET": None, "FT.INFO": None, "FT._LIST": None,
}
#: Commands that walk a collection: their size is capped so the console can't stall the server.
CAPS = {"LRANGE": (2, 3, 99), "ZRANGE": (2, 3, 99), "XRANGE": None, "XREVRANGE": None}
MAX_LINES = 200

HELP = """Read-only Redis console. You can run commands that read, for example:
  INFO memory | INFO stats | INFO replication | INFO keyspace
  CONFIG GET maxmemory-policy        SLOWLOG GET 10        LATENCY LATEST
  SCAN 0 MATCH page:* COUNT 100      TYPE key   TTL key   MEMORY USAGE key
  XINFO GROUPS orders                XPENDING orders mailer - + 10
  CLIENT LIST                        ROLE
Prefix a command with @sentinel to ask a Sentinel (e.g. @sentinel SENTINEL MASTERS),
or @replica to ask the replica. Commands that write, KEYS, FLUSH*, DEBUG and CONFIG SET
are refused: diagnose here; the platform's reset repairs the scenario."""


class Refused(Exception):
    pass


def parse(line: str) -> tuple[str, list[str]]:
    """Split a console line into a target (primary, replica, sentinel) and argv; refuse what isn't allowed."""
    try:
        parts = shlex.split(line.strip())
    except ValueError as e:
        raise Refused(f"(error) {e}")
    target = "primary"
    if parts and parts[0].startswith("@"):
        target = parts.pop(0)[1:].lower()
        if target not in ("primary", "replica", "sentinel"):
            raise Refused("(error) targets are @primary, @replica and @sentinel")
    if parts and parts[0].lower() == "redis-cli":
        parts = parts[1:]
    if not parts:
        raise Refused("(error) empty command")
    cmd = parts[0].upper()
    if cmd not in ALLOWED:
        raise Refused(f"(error) {cmd} is not available in this read-only console" + (" (KEYS blocks the server; use SCAN)" if cmd == "KEYS" else "") + ". Type HELP.")
    subs = ALLOWED[cmd]
    if subs is not None:
        if len(parts) < 2 or parts[1].upper() not in subs:
            raise Refused(f"(error) {cmd} {parts[1].upper() if len(parts) > 1 else ''} is not available; allowed: {', '.join(sorted(subs))}")
    if target == "sentinel" and cmd not in ("SENTINEL", "PING", "INFO", "ROLE"):
        raise Refused("(error) a Sentinel answers SENTINEL, INFO, ROLE and PING")
    if cmd in ("LRANGE", "ZRANGE") and len(parts) >= 4:
        try:
            start, stop = int(parts[2]), int(parts[3])
            if stop < 0 or stop - start > 99:
                parts[3] = str(start + 99)
        except ValueError:
            pass
    if cmd in ("XRANGE", "XREVRANGE") and "COUNT" not in [p.upper() for p in parts]:
        parts += ["COUNT", "50"]
    return target, parts


def fmt(v: Any, indent: str = "") -> list[str]:
    """redis-cli's way of printing replies."""
    if v is None:
        return ["(nil)"]
    if isinstance(v, bool):
        return [f"(integer) {int(v)}"]
    if isinstance(v, int):
        return [f"(integer) {v}"]
    if isinstance(v, float):
        return [f"(double) {v:g}"]
    if isinstance(v, bytes):
        v = v.decode(errors="replace")
    if isinstance(v, str):
        if "\n" in v:
            return v.rstrip("\n").splitlines()
        return [f'"{v}"']
    if isinstance(v, dict):
        items: list = []
        for k, x in v.items():
            items += [k, x]
        v = items
    if isinstance(v, (list, tuple, set)):
        v = list(v)
        if not v:
            return ["(empty array)"]
        out: list[str] = []
        width = len(str(len(v)))
        for i, x in enumerate(v, 1):
            sub = fmt(x, indent + " " * (width + 2))
            out.append(f"{str(i).rjust(width)}) {sub[0]}")
            out += [" " * (width + 2) + s for s in sub[1:]]
            if len(out) > MAX_LINES:
                out.append(f"... ({len(v) - i} more)")
                break
        return out
    return [str(v)]


async def run_line(line: str, clients: dict[str, Any]) -> dict:
    """``clients``: async redis clients by target (primary, replica, sentinel), decode_responses on."""
    if line.strip().lower() in ("help", "?"):
        return {"ok": True, "output": HELP}
    try:
        target, argv = parse(line)
    except Refused as e:
        return {"ok": False, "output": str(e)}
    client = clients.get(target)
    if client is None:
        return {"ok": False, "output": f"(error) no {target} to ask right now"}
    try:
        options = {}
        if argv[0].upper() == "XPENDING" and len(argv) > 3:
            options["parse_detail"] = True  # the range form; redis-py parses it as the summary otherwise
        reply = await client.execute_command(*argv, **options)
    except Exception as e:  # ResponseError, connection errors: shown like redis-cli does
        return {"ok": False, "output": f"(error) {e}"}
    if argv[0].upper() == "INFO" and isinstance(reply, dict):
        return {"ok": True, "output": "\n".join(f"{k}:{v}" for k, v in reply.items())}
    return {"ok": True, "output": "\n".join(fmt(reply))}
