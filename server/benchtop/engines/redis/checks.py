"""Checks for Redis lessons: they grade what Redis holds and what the program sent.

Every check observes behaviour: keys, values, TTLs and encodings read through admin
connections to each node's real port; INFO, CONFIG, SLOWLOG and stream state; the
commands, round trips, connections and errors the tap recorded; the lab's event log; the
program's output. None reads the learner's source. Messages say what was observed and,
where it helps, where to look; never the answer.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any, Awaitable, Callable

from redis.exceptions import AskError, MovedError, RedisError, ResponseError

from .labclient import LabClient

PASS, FAIL, PENDING = "pass", "fail", "pending"
DEFERRED = {"query", "answer", "backend"}


def result(check: dict, status: str, detail: str = "") -> dict:
    return {"id": check.get("id"), "title": check.get("title"), "type": check.get("type"), "status": status, "detail": detail}


def hint(check: dict) -> str:
    return (" " + check["hint"]) if check.get("hint") else ""


def _fmt(items: list, limit: int = 5) -> str:
    items = list(dict.fromkeys(str(i) for i in items))
    shown = ", ".join(f"`{i}`" for i in items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _num(v: Any) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v))
    except (TypeError, ValueError):
        return None


def _match(actual: Any, expected: Any) -> bool:
    if expected == "*":
        return actual is not None
    if isinstance(expected, dict):
        a = _num(actual)
        if a is None:
            return False
        return all({"gt": a > v, "gte": a >= v, "min": a >= v, "lt": a < v, "lte": a <= v, "max": a <= v, "eq": a == v}.get(op, True) for op, v in expected.items())
    if isinstance(expected, str) and expected.startswith("~"):
        return re.search(expected[1:], str(actual)) is not None
    if isinstance(expected, bool) or isinstance(actual, bool):
        return str(actual).lower() == str(expected).lower()
    if isinstance(expected, (int, float)):
        a = _num(actual)
        return a is not None and a == float(expected)
    return str(actual) == str(expected)


def _count(n: int, spec: Any, default_min: int = 1) -> tuple[bool, str]:
    if spec is None:
        spec = {"min": default_min}
    if isinstance(spec, int):
        spec = {"min": spec, "max": spec}
    lo, hi = spec.get("min", 0), spec.get("max")
    if n < lo:
        return False, (f"exactly {lo}" if hi == lo else f"at least {lo}")
    if hi is not None and n > hi:
        return False, (f"exactly {hi}" if hi == lo else f"at most {hi}")
    return True, ""


# The shared runtime grades quiz queries with the engine's checks module and calls these names.
_value_matches = _match
_count_ok = _count


def _bound(spec: Any) -> str:
    if isinstance(spec, dict):
        words = {"gt": "more than", "gte": "at least", "lt": "less than", "lte": "at most", "eq": "exactly", "min": "at least", "max": "at most"}
        return " and ".join(f"{words.get(k, k)} {v:,}" if isinstance(v, (int, float)) else f"{words.get(k, k)} {v}" for k, v in spec.items())
    return f"`{spec}`"


def _subset(actual: Any, expected: Any) -> bool:
    if expected == {}:
        return isinstance(actual, dict)
    if isinstance(expected, dict) and not set(expected) <= {"gt", "gte", "lt", "lte", "min", "max", "eq"}:
        return isinstance(actual, dict) and all(k in actual and _subset(actual[k], v) for k, v in expected.items())
    return _match(actual, expected)


# ------------------------------------------------------------------ reading Redis


class Admin:
    """Admin connections to a sandbox's nodes, opened on demand and closed after the checks."""

    def __init__(self, lab: LabClient, state: dict):
        self.lab, self.state = lab, state
        self.clients: dict[str, Any] = {}

    def nodes(self, kind: str = "redis") -> list[dict]:
        return [n for n in self.state.get("nodes", []) if n["kind"] == kind and n.get("state") == "running"]

    def primaries(self) -> list[str]:
        return [n["name"] for n in self.nodes() if n["role"] in ("primary", "site")] or [n["name"] for n in self.nodes()]

    def default(self) -> str:
        names = [n["name"] for n in self.state.get("nodes", [])]
        for want in ("redis", "site-a"):
            if want in names:
                return want
        return next((n for n in self.primaries()), names[0] if names else "redis")

    def client(self, node: str):
        if node not in self.clients:
            self.clients[node] = self.lab.admin(self.state, node)
        return self.clients[node]

    def targets(self, node: str | None) -> list[str]:
        """Nodes to read a key from: the one asked for; in a cluster, every primary."""
        if node:
            return [node]
        if self.state.get("topology") == "cluster":
            return self.primaries()
        return [self.default()]

    async def close(self) -> None:
        for c in self.clients.values():
            try:
                await c.aclose()
            except Exception:
                pass


async def _scan(admin: Admin, pattern: str, node: str | None, limit: int = 200000) -> list[str]:
    keys: list[str] = []
    for n in admin.targets(node):
        async for k in admin.client(n).scan_iter(match=pattern, count=2000):
            keys.append(k)
            if len(keys) >= limit:
                return keys
    return keys


async def _on_owner(admin: Admin, node: str | None, fn):
    """Run ``fn(client)`` on the node that owns the key (in a cluster, the primary that answers)."""
    last: Exception | None = None
    for n in admin.targets(node):
        try:
            return await fn(admin.client(n))
        except ResponseError as e:
            # The parser strips the MOVED/ASK prefix from the message, so match by type too.
            if isinstance(e, (MovedError, AskError)) or str(e).startswith(("MOVED", "ASK")):
                last = e
                continue
            raise
    if last:
        raise last
    return None


async def _value(admin: Admin, c: dict) -> Any:
    key, node = c["key"], c.get("node")

    async def read(cl):
        t = await cl.type(key)
        if t == "none":
            return t, None
        if c.get("json_path"):
            return t, await cl.execute_command("JSON.GET", key, c["json_path"])
        if t == "string":
            return t, await cl.get(key)
        if t == "hash":
            return t, (await cl.hget(key, c["field"])) if c.get("field") else await cl.hgetall(key)
        if t == "list":
            return t, await cl.lrange(key, 0, -1)
        if t == "set":
            return t, sorted(await cl.smembers(key))
        if t == "zset":
            rows = await cl.zrange(key, 0, -1, desc=c.get("order") == "desc", withscores=True)
            return t, rows
        if t == "stream":
            return t, await cl.xlen(key)
        if t == "ReJSON-RL":
            return t, await cl.execute_command("JSON.GET", key, c.get("json_path", "$"))
        return t, None

    return await _on_owner(admin, node, read)


# ------------------------------------------------------------------ records

def _work(ctx: dict) -> list[dict]:
    return [r for r in ctx["records"]]


def _cmd_matches(r: dict, want: Any) -> bool:
    if want is None:
        return True
    names = want if isinstance(want, list) else [want]
    for w in names:
        w = str(w)
        if w.startswith("~") and re.search(w[1:], r["cmd"], re.I):
            return True
        if r["cmd"].upper() == w.upper() or r["cmd"].split("|")[0].upper() == w.upper():
            return True
    return False


def _filter(ctx: dict, c: dict) -> list[dict]:
    out = []
    for r in _work(ctx):
        if r.get("handshake") and not c.get("cmd"):
            continue
        if not _cmd_matches(r, c.get("cmd")):
            continue
        if c.get("node") and not _match(r["node"], c["node"]):
            continue
        if c.get("client") is not None and not _match(r.get("client") or "", c["client"]):
            continue
        args = c.get("args")
        if isinstance(args, str):
            if not re.search(args, " ".join(r.get("args") or [])):
                continue
        elif isinstance(args, list):
            have = r.get("args") or []
            if any(i >= len(have) or not _match(have[i], a) for i, a in enumerate(args) if a is not None):
                continue
        err = c.get("err")
        if err == "none" and r.get("err"):
            continue
        if err not in (None, "none", "any") and not re.search(str(err).removeprefix("~"), r.get("err") or "", re.I):
            continue
        if err == "any" and not r.get("err"):
            continue
        if c.get("held") is not None and bool(r.get("held_ms")) != bool(c["held"]):
            continue
        out.append(r)
    return out


def _cmd_label(c: dict) -> str:
    cmd = c.get("cmd")
    if cmd is None:
        return "commands"
    if isinstance(cmd, list):
        return " / ".join(str(x).lstrip("~") for x in cmd)
    return str(cmd).lstrip("~")


# ------------------------------------------------------------------ checks

Check = Callable[[dict, Any, dict], Awaitable[dict]]
CHECKS: dict[str, Check] = {}


def check(name: str):
    def deco(fn: Check) -> Check:
        CHECKS[name] = fn
        return fn
    return deco


@check("keys")
async def keys(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    pattern = c.get("pattern", "*")
    found = await _scan(admin, pattern, c.get("node"))
    found = [k for k in found if not k.startswith("_lab:")]
    if c.get("absent"):
        if found:
            return result(c, FAIL, (c.get("fail") or f"{len(found)} key(s) match `{pattern}`; expected none: {_fmt(found)}.") + hint(c))
        return result(c, PASS, c.get("pass") or f"No key matches `{pattern}`.")
    ok, want = _count(len(found), c.get("count"), 1)
    if not ok:
        return result(c, FAIL, (c.get("fail") or f"{len(found):,} key(s) match `{pattern}`; expected {want}.") + hint(c))
    sample = found[:2000]
    bad: list[str] = []
    why = ""
    for k in sample:
        async def props(cl, k=k):
            out = {}
            if "key_type" in c:
                out["type"] = await cl.type(k)
            if "ttl" in c or c.get("no_ttl") is False or c.get("no_ttl") is True:
                out["ttl"] = await cl.ttl(k)
            if "encoding" in c:
                out["encoding"] = await cl.object("encoding", k)
            return out
        p = await _on_owner(admin, c.get("node"), props)
        if p is None:
            continue
        if "key_type" in c and p["type"] != c["key_type"]:
            bad.append(k)
            why = why or f"`{k}` is a {p['type']}, expected a {c['key_type']}"
        elif c.get("no_ttl") is False and p["ttl"] == -1:
            bad.append(k)
            why = why or "they have no TTL (TTL −1)"
        elif c.get("no_ttl") is True and p["ttl"] != -1:
            bad.append(k)
            why = why or f"`{k}` has a TTL ({p['ttl']} s); it should not expire"
        elif "ttl" in c and (p["ttl"] < 0 or not _match(p["ttl"], c["ttl"])):
            bad.append(k)
            why = why or (f"`{k}` has no TTL" if p["ttl"] == -1 else f"`{k}` has TTL {p['ttl']} s, expected {_bound(c['ttl'])}")
        elif "encoding" in c and not _match(p["encoding"], c["encoding"]):
            bad.append(k)
            why = why or f"`{k}` is encoded as {p['encoding']}"
    if bad:
        return result(c, FAIL, (c.get("fail") or f"{len(bad)} of {len(sample)} `{pattern}` keys are not right: {why}. For example {_fmt(bad, 3)}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{len(found):,} key(s) match `{pattern}`, all as expected.")


@check("value")
async def value(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    t, v = await _value(admin, c)
    where = f"`{c['key']}`" + (f" field `{c['field']}`" if c.get("field") else "") + (f" at `{c['json_path']}`" if c.get("json_path") else "")
    if c.get("absent"):
        if t != "none" and v is not None:
            return result(c, FAIL, (c.get("fail") or f"{where} still exists.") + hint(c))
        return result(c, PASS, c.get("pass") or f"{where} does not exist.")
    if t == "none" or v is None:
        return result(c, FAIL, (c.get("fail") or f"{where} does not exist.") + hint(c))
    if "equals" in c and not _match(v, c["equals"]):
        return result(c, FAIL, (c.get("fail") or f"{where} is `{_short(v)}`, which is not the expected value.") + hint(c))
    if "range" in c and not _match(v, c["range"]):
        return result(c, FAIL, (c.get("fail") or f"{where} is {_short(v)}; expected {_bound(c['range'])}.") + hint(c))
    if "contains" in c and str(c["contains"]) not in json.dumps(v, default=str):
        return result(c, FAIL, (c.get("fail") or f"{where} does not contain `{c['contains']}`.") + hint(c))
    if "members" in c:
        got = [m[0] if isinstance(m, (list, tuple)) else m for m in (v if isinstance(v, list) else [])]
        want = [str(x) for x in c["members"]]
        if c.get("ordered") and got[: len(want)] != want:
            return result(c, FAIL, (c.get("fail") or f"{where} starts with {_fmt(got[:len(want)], 10)}; that is not the expected order.") + hint(c))
        if not c.get("ordered") and not set(want) <= set(got):
            missing = [m for m in want if m not in got]
            return result(c, FAIL, (c.get("fail") or f"{where} is missing {_fmt(missing)}.") + hint(c))
    if "length" in c:
        n = len(v) if isinstance(v, (list, dict)) else (int(v) if t == "stream" else len(str(v)))
        ok, want = _count(n, c["length"], 0)
        if not ok:
            return result(c, FAIL, (c.get("fail") or f"{where} has {n:,} item(s); expected {want}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{where} is as expected.")


def _short(v: Any) -> str:
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return s if len(s) <= 80 else s[:77] + "..."


@check("commands")
async def commands(c: dict, run, ctx: dict) -> dict:
    got = _filter(ctx, c)
    ok, want = _count(len(got), c.get("count"), 1)
    label = _cmd_label(c)
    node = c.get("node")
    if node:
        label += f" to {'a node matching ' if str(node).startswith('~') else ''}`{str(node).lstrip('~')}`"
    if c.get("err") == "none":
        label += " that succeeded"
    elif c.get("err") not in (None, "any"):
        label += f" refused with `{str(c['err']).lstrip('^')}`"
    if not ok:
        if not got:
            msg = f"Your program sent no {label}" + (f" from client `{c['client']}`" if c.get("client") else "") + "."
            if node or c.get("err") not in (None, "any"):
                anywhere = _filter(ctx, {k: v for k, v in c.items() if k not in ("node", "err")})
                if anywhere:
                    where = sorted({r["node"] for r in anywhere})
                    errs = [r["err"] for r in anywhere if r.get("err")]
                    msg += f" It sent {len(anywhere):,} to {', '.join(where)}" + (f" ({len(errs):,} failed: {_fmt(errs, 1)})" if errs else "") + "."
        else:
            msg = f"Your program sent {label} {len(got):,} time(s); expected {want}."
            errs = [r["err"] for r in got if r.get("err")]
            if errs and c.get("err") in (None, "any"):
                msg += f" Errors: {_fmt(errs, 2)}."
        return result(c, FAIL, (c.get("fail") or msg) + hint(c))
    return result(c, PASS, c.get("pass") or f"Your program sent {label} {len(got):,} time(s).")


@check("round_trips")
async def round_trips(c: dict, run, ctx: dict) -> dict:
    recs = _filter(ctx, {k: v for k, v in c.items() if k in ("cmd", "client", "node")})
    trips = len({(r["conn"], r.get("batch")) for r in recs})
    n = len(recs)
    if "max" in c and trips > c["max"]:
        return result(c, FAIL, (c.get("fail") or f"{n:,} commands arrived in {trips:,} round trips; at most {c['max']:,} expected.") + hint(c))
    if "min" in c and trips < c["min"]:
        return result(c, FAIL, (c.get("fail") or f"{n:,} commands arrived in {trips:,} round trip(s); at least {c['min']:,} expected.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{n:,} commands in {trips:,} round trip(s).")


@check("connections")
async def connections(c: dict, run, ctx: dict) -> dict:
    conns = [x for x in ctx["conns"] if c.get("client") is None or _match(x.get("name") or "", c["client"])]
    if c.get("node"):
        conns = [x for x in conns if x["node"] == c["node"]]
    n = len(conns)
    if "max" in c and n > c["max"]:
        return result(c, FAIL, (c.get("fail") or f"Your program opened {n:,} connections; at most {c['max']:,} expected.") + hint(c))
    if "min" in c and n < c["min"]:
        return result(c, FAIL, (c.get("fail") or f"Your program opened {n:,} connection(s); at least {c['min']:,} expected.") + hint(c))
    return result(c, PASS, c.get("pass") or f"Your program opened {n:,} connection(s).")


@check("info")
async def info(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    node = c.get("node") or admin.default()
    data = await admin.client(node).info(c.get("section", "default"))
    field = c["field"]
    v = data.get(field)
    if v is None and "." in field:  # keyspace db0.keys
        head, sub = field.split(".", 1)
        v = (data.get(head) or {}).get(sub) if isinstance(data.get(head), dict) else None
    want = c.get("equals", c.get("range"))
    if want is not None and not _match(v, want):
        return result(c, FAIL, (c.get("fail") or f"{field} on {node} is {v}; expected {_bound(want)}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{field} on {node} is {v}.")


@check("config")
async def config(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    nodes = [c["node"]] if c.get("node") else [n["name"] for n in admin.nodes()]
    for node in nodes:
        v = (await admin.client(node).config_get(c["key"])).get(c["key"])
        if not _match(v, c["equals"]):
            return result(c, FAIL, (c.get("fail") or f"{c['key']} on {node} is `{v}`.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{c['key']} is `{c['equals']}`.")


@check("stream")
async def stream(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    key = c["key"]

    async def read(cl):
        out = {"length": await cl.xlen(key)}
        if c.get("group"):
            try:
                summ = await cl.xpending(key, c["group"])
            except ResponseError as e:
                return out | {"error": str(e)}
            out["pending"] = summ.get("pending", 0)
            out["consumers"] = summ.get("consumers") or []
            if summ.get("pending"):
                rows = await cl.xpending_range(key, c["group"], "-", "+", 200)
                out["delivered_max"] = max((r["times_delivered"] for r in rows), default=0)
                out["idle_max"] = max((r["time_since_delivered"] for r in rows), default=0)
        return out
    s = await _on_owner(admin, c.get("node"), read)
    if s.get("error"):
        return result(c, FAIL, f"Could not read group `{c['group']}` on `{key}`: {s['error']}." + hint(c))
    if "length" in c:
        ok, want = _count(s["length"], c["length"], 0)
        if not ok:
            return result(c, FAIL, (c.get("fail") or f"`{key}` holds {s['length']:,} entries; expected {want}.") + hint(c))
    if "pending" in c:
        ok, want = _count(s.get("pending", 0), c["pending"], 0)
        if not ok:
            owners = ", ".join(f"{x['name']} ({x['pending']})" for x in s.get("consumers", []))
            return result(c, FAIL, (c.get("fail") or f"`{key}` group `{c['group']}` has {s.get('pending', 0)} pending (delivered, never acknowledged) entries" + (f", owned by {owners}" if owners else "") + f"; expected {want}.") + hint(c))
    if "delivered_max" in c and s.get("pending") and not _match(s.get("delivered_max", 0), c["delivered_max"]):
        return result(c, FAIL, (c.get("fail") or f"A pending entry has been delivered {s['delivered_max']} times.") + hint(c))
    return result(c, PASS, c.get("pass") or f"`{key}`: {s['length']:,} entries" + (f", {s.get('pending', 0)} pending in `{c['group']}`" if c.get("group") else "") + ".")


@check("slowlog")
async def slowlog(c: dict, run, ctx: dict) -> dict:
    admin: Admin = ctx["admin"]
    since = (run.started_at or 0) - 1
    entries = []
    for node in ([c["node"]] if c.get("node") else [n["name"] for n in admin.nodes()]):
        for e in await admin.client(node).slowlog_get(128):
            if e.get("start_time", 0) < since:
                continue
            cmd = e.get("command") or ""
            cmd = cmd.decode(errors="replace") if isinstance(cmd, bytes) else str(cmd)
            if c.get("cmd") and not cmd.upper().startswith(str(c["cmd"]).upper()):
                continue
            if "min_us" in c and e.get("duration", 0) < c["min_us"]:
                continue
            entries.append((node, cmd, e.get("duration", 0)))
    ok, want = _count(len(entries), c.get("count"), 0)
    if not ok:
        if entries:
            worst = max(entries, key=lambda x: x[2])
            return result(c, FAIL, (c.get("fail") or f"SLOWLOG on {worst[0]} has {len(entries)} entr{'y' if len(entries) == 1 else 'ies'} from this run; the slowest: `{worst[1][:60]}` took {worst[2]:,} µs.") + hint(c))
        return result(c, FAIL, (c.get("fail") or f"SLOWLOG has no matching entry from this run; expected {want}.") + hint(c))
    return result(c, PASS, c.get("pass") or ("No slow commands from this run." if not entries else f"{len(entries)} slow command(s) logged, as expected."))


@check("events")
async def events(c: dict, run, ctx: dict) -> dict:
    evs = [e for e in ctx["events"] if _match(e.get("op"), c["kind"]) and e.get("t", 0) >= (run.started_at or 0) - 1]
    ok, want = _count(len(evs), c.get("count"), 1)
    if not ok:
        return result(c, FAIL, (c.get("fail") or f"The lab recorded {len(evs)} `{c['kind']}` event(s) during the run; expected {want}.") + hint(c))
    return result(c, PASS, c.get("pass") or f"{len(evs)} `{c['kind']}` event(s).")


def _stdout(ctx: dict) -> str:
    return "\n".join(o["text"] for o in ctx.get("output", []) if o.get("stream") == "stdout")


def _last_json(ctx: dict) -> dict | None:
    for line in reversed(_stdout(ctx).splitlines()):
        line = line.strip()
        if line.startswith("{"):
            try:
                j = json.loads(line)
                if isinstance(j, dict):
                    return j
            except ValueError:
                continue
    return None


async def _observe(admin: Admin, ctx: dict, obs: dict) -> float | None:
    if "keys" in obs:
        return float(len(await _scan(admin, obs["keys"], obs.get("node"))))
    if "key" in obs:
        _, v = await _value(admin, obs)
        return _num(v)
    if "commands" in obs:
        return float(len(_filter(ctx, obs["commands"])))
    return None


@check("report")
async def report(c: dict, run, ctx: dict) -> dict:
    found = _last_json(ctx)
    if found is None:
        return result(c, FAIL, "No line of output is a JSON object: print your report as one JSON line." + hint(c))
    for name, spec in (c.get("json") or {}).items():
        if name not in found:
            return result(c, FAIL, f"Your report has no `{name}`." + hint(c))
        if not _subset(found[name], spec):
            return result(c, FAIL, (c.get("fail") or f"Your report says {name}={json.dumps(found[name])}, which is not right.") + hint(c))
    for name, spec in (c.get("compare") or {}).items():
        if name not in found:
            return result(c, FAIL, f"Your report has no `{name}`." + hint(c))
        observed = await _observe(ctx["admin"], ctx, spec)
        if observed is None:
            return result(c, FAIL, f"Check error: nothing to compare `{name}` with.")
        expected = float(spec.get("offset", 0)) + float(spec.get("scale", 1)) * observed
        mine = _num(found[name])
        tol = float(spec.get("tolerance", 0))
        if mine is None or abs(mine - expected) > tol:
            return result(c, FAIL, (c.get("fail") or f"You report {name}={found[name]}; the checker observes {expected:g}.") + hint(c))
    return result(c, PASS, c.get("pass") or "Your report matches what the checker observes.")


@check("output")
async def output(c: dict, run, ctx: dict) -> dict:
    out = _stdout(ctx)
    if "contains" in c and str(c["contains"]) not in out:
        return result(c, FAIL, (c.get("fail") or f"The output has no {c['contains']!r}.") + hint(c))
    if "regex" in c and not re.search(c["regex"], out, re.M):
        return result(c, FAIL, (c.get("fail") or "No line of output has the expected form.") + hint(c))
    if "not_contains" in c and str(c["not_contains"]) in out:
        return result(c, FAIL, (c.get("fail") or f"The output contains {c['not_contains']!r}.") + hint(c))
    if "json" in c:
        found = _last_json(ctx)
        if found is None:
            return result(c, FAIL, "No line of output is a JSON object." + hint(c))
        if not _subset(found, c["json"]):
            return result(c, FAIL, (c.get("fail") or f"The program printed {json.dumps(found)[:200]}, which is not what was expected.") + hint(c))
    return result(c, PASS, c.get("pass") or "The output is as expected.")


@check("exit")
async def exit_ok(c: dict, run, ctx: dict) -> dict:
    code = ctx.get("exit_code")
    if code != 0:
        err = [o["text"] for o in ctx.get("output", []) if o.get("stream") == "stderr"]
        last = next((ln for ln in reversed(err) if ln.strip()), "")
        return result(c, FAIL, (c.get("fail") or f"The program exited {code}" + (f": {last.strip()[:200]}" if last else ".")) + hint(c))
    return result(c, PASS, c.get("pass") or "The program finished without an error.")


@check("duration")
async def duration(c: dict, run, ctx: dict) -> dict:
    ms = ctx.get("duration_ms") or 0
    if ms > float(c["max_s"]) * 1000:
        return result(c, FAIL, (c.get("fail") or f"The program took {ms / 1000:.2f} s; at most {c['max_s']} s expected.") + hint(c))
    return result(c, PASS, c.get("pass") or f"The program took {ms / 1000:.2f} s.")


# ------------------------------------------------------------------ evaluation

async def evaluate(checks: list[dict], run, ctx: dict) -> list[dict]:
    out = []
    for c in checks:
        if c["type"] in DEFERRED:
            continue
        if ctx.get("collecting"):
            out.append(result(c, PENDING, "checking..."))
            continue
        fn = CHECKS.get(c["type"])
        if not fn:
            out.append(result(c, FAIL, f"Unknown check type `{c['type']}`."))
            continue
        try:
            out.append(await fn(c, run, ctx))
        except RedisError as e:
            out.append(result(c, FAIL, f"The checker could not read Redis: {type(e).__name__}: {e}." + hint(c)))
        except Exception as e:  # a bad check definition shouldn't crash a run
            out.append(result(c, FAIL, f"Check error: {type(e).__name__}: {e}"))
    return out


def register(name: str):
    """Decorator for plugins that add check types."""
    return check(name)


__all__ = ["Admin", "CHECKS", "DEFERRED", "FAIL", "PASS", "PENDING", "evaluate", "register", "result", "time"]
