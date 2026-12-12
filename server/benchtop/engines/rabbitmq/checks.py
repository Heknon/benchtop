"""Check engine: grade a lesson against the broker state a run left behind.

Checks are declared in lesson front matter. They describe what RabbitMQ should
look like after the learner's code ran: queues, bindings, messages, counters,
events, the ledger of side effects. Each failing check explains what it saw, so
the learner gets a nudge rather than a red cross.
"""

from __future__ import annotations

import difflib
import re
from collections import defaultdict
from typing import Any, Callable

PASS, FAIL, PENDING = "pass", "fail", "pending"


def result(check: dict, status: str, detail: str = "") -> dict:
    return {"id": check["id"], "title": check.get("title", check["id"]), "type": check["type"], "status": status, "detail": detail}


def _fmt_list(items: list[str], limit: int = 6) -> str:
    items = list(dict.fromkeys(items))
    shown = ", ".join(f"`{i}`" for i in items[:limit])
    return shown + (f" and {len(items) - limit} more" if len(items) > limit else "")


def _closest(name: str, options: list[str]) -> str:
    match = difflib.get_close_matches(name, options, n=1, cutoff=0.5)
    return f" Did you mean `{match[0]}`?" if match else ""


def _value_matches(actual: Any, expected: Any) -> bool:
    if expected == "*":
        return actual is not None
    if isinstance(expected, dict):
        # A bound like {gte: 1} needs a real number: the string "3" is exactly the
        # mistake lessons about attribute types exist to catch.
        if isinstance(actual, bool) or not isinstance(actual, (int, float)):
            return False
        a = float(actual)
        return all(
            {"gt": a > v, "gte": a >= v, "lt": a < v, "lte": a <= v}.get(op, True) for op, v in expected.items()
        )
    if isinstance(expected, bool) or isinstance(actual, bool):
        return str(actual).lower() == str(expected).lower()
    if isinstance(expected, str) and expected.startswith("~"):
        return re.search(expected[1:], str(actual)) is not None
    if isinstance(expected, (int, float)):
        return isinstance(actual, (int, float)) and not isinstance(actual, bool) and float(actual) == float(expected)
    return str(actual) == str(expected)


def _count_ok(n: int, spec: dict | int | None, default_min: int = 1) -> tuple[bool, str]:
    if spec is None:
        spec = {"min": default_min}
    if isinstance(spec, int):
        spec = {"min": spec, "max": spec}
    lo, hi = spec.get("min", 0), spec.get("max")
    if n < lo:
        return False, f"at least {lo}"
    if hi is not None and n > hi:
        return False, f"at most {hi}"
    return True, ""


# ------------------------------------------------------------------ matching

# Fields compared as "these keys at least", not as a whole value.
NESTED = {"arguments", "effective", "definition", "properties", "headers", "json", "props", "client_properties"}


def _get(obj: Any, path: str) -> Any:
    """Read `a.b.c` from nested dicts (and list indexes)."""
    cur = obj
    for part in str(path).split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def _matches(obj: dict, where: dict) -> tuple[bool, str]:
    """Does obj satisfy every condition? Returns the first mismatch as prose."""
    for key, expected in (where or {}).items():
        if key.endswith("_absent"):
            field = key[: -len("_absent")]
            present = [k for k in (expected or []) if k in (obj.get(field) or {})]
            if present:
                return False, f"`{field}` has {_fmt_list(present)}, which should not be set"
            continue
        actual = obj.get(key) if "." not in key else _get(obj, key)
        if key in NESTED and isinstance(expected, dict):
            sub = actual or {}
            for k, v in expected.items():
                got = _get(sub, k)
                if v is None:
                    if got is not None:
                        return False, f"`{key}.{k}` is `{got}`, expected it unset"
                    continue
                if not _value_matches(got, v):
                    return False, (f"`{key}.{k}` is `{got}`" if got is not None else f"`{key}.{k}` is not set") + f", expected {_describe(v)}"
            continue
        if isinstance(expected, list):
            if not isinstance(actual, list) or sorted(map(str, actual)) != sorted(map(str, expected)):
                return False, f"`{key}` is `{actual}`, expected `{expected}`"
            continue
        if not _value_matches(actual, expected):
            return False, (f"`{key}` is `{_show(actual)}`" if actual is not None else f"`{key}` is not set") + f", expected {_describe(expected)}"
    return True, ""


def _show(v: Any) -> str:
    if isinstance(v, dict):
        return ", ".join(f"{k} {n}" for k, n in v.items())
    if isinstance(v, str) and v.startswith("~"):
        return f"something matching {v[1:]}"
    return str(v)


def _describe(expected: Any) -> str:
    if isinstance(expected, dict):
        words = {"gt": "more than", "gte": "at least", "lt": "less than", "lte": "at most"}
        return " and ".join(f"{words.get(k, k)} {v}" for k, v in expected.items())
    if isinstance(expected, str) and expected.startswith("~"):
        return f"something matching `{expected[1:]}`"
    return f"`{expected}`"


def _find(items: list[dict], check: dict, kind: str, label: Callable[[dict], str], name_key: str = "name") -> dict:
    """Shared logic for "find objects matching `where`": the explanation is the point."""
    where = check.get("where", {})
    hits = [i for i in items if _matches(i, where)[0]]
    ok, need = _count_ok(len(hits), check.get("count"))
    if ok:
        return result(check, PASS, check.get("pass", f"Found {len(hits)} matching {kind}{'' if len(hits) == 1 else 's'}: {_fmt_list([label(h) for h in hits], 4)}."))
    if hits and need.startswith("at most"):
        return result(check, FAIL, check.get("hint_too_many", f"Found {len(hits)} matching {kind}s ({_fmt_list([label(h) for h in hits], 4)}); expected {need}."))
    # Explain the nearest miss: same name first, then anything.
    named = [i for i in items if name_key in where and _value_matches(i.get(name_key), where[name_key])]
    pool = named or items
    if not items:
        msg = f"No {kind}s at all in this run's vhost."
    elif not named and name_key in where and isinstance(where[name_key], str) and not where[name_key].startswith("~"):
        msg = f"No {kind} named `{where[name_key]}`. Found {_fmt_list([str(i.get(name_key)) for i in items])}.{_closest(where[name_key], [str(i.get(name_key)) for i in items])}"
    else:
        reason = _matches(pool[0], where)[1]
        msg = f"{kind.capitalize()} {label(pool[0])}: {reason}." if reason else f"Found {len(hits)} matching {kind}s; expected {need}."
    if check.get("hint"):
        msg += " " + check["hint"]
    return result(check, FAIL, msg)


def _pending(ctx: dict, check: dict, what: str = "Waiting for the run to finish…") -> dict | None:
    if ctx.get("collecting"):
        return result(check, PENDING, what)
    return None


def _snap(b: dict) -> dict:
    return b.get("snapshot") or {}


# ------------------------------------------------------------------ topology


def check_queue(check: dict, b: dict, ctx: dict) -> dict:
    return _pending(ctx, check) or _find(_snap(b).get("queues", []), check, "queue", lambda q: f"`{q['name']}`")


def check_spread(check: dict, b: dict, ctx: dict) -> dict:
    """Queues matching `where`, grouped by `by` (default: node): no group may hold more than `max_share`."""
    if (p := _pending(ctx, check)):
        return p
    by = check.get("by", "node")
    qs = [q for q in _snap(b).get("queues", []) if _matches(q, check.get("where", {}))[0]]
    if not qs:
        return result(check, FAIL, "No matching queues. " + check.get("hint", ""))
    groups: dict[str, list[str]] = {}
    for q in qs:
        groups.setdefault(str(q.get(by)), []).append(q["name"])
    worst = max(groups, key=lambda g: len(groups[g]))
    share = len(groups[worst]) / len(qs)
    summary = ", ".join(f"{g}: {len(v)}" for g, v in sorted(groups.items()))
    if share > float(check.get("max_share", 0.5)):
        return result(check, FAIL, f"`{worst}` has {len(groups[worst])} of {len(qs)} queues ({summary}). " + check.get("hint", ""))
    return result(check, PASS, check.get("pass", f"Spread by {by}: {summary}."))


def check_exchange(check: dict, b: dict, ctx: dict) -> dict:
    return _pending(ctx, check) or _find(_snap(b).get("exchanges", []), check, "exchange", lambda x: f"`{x['name']}` ({x.get('type')})")


def check_binding(check: dict, b: dict, ctx: dict) -> dict:
    if (p := _pending(ctx, check)):
        return p
    bindings = [x | {"name": x["destination"]} for x in _snap(b).get("bindings", [])]
    res = _find(bindings, check, "binding", lambda x: f"`{x['source'] or '(default)'}` → `{x['destination']}` with key `{x['routing_key']}`", name_key="destination")
    if res["status"] == FAIL and "routes" in check:
        # Explain routing in terms of the key the learner was asked to route.
        res["detail"] += " " + _route_hint(check["routes"], bindings)
    return res


def _topic_match(pattern: str, key: str) -> bool:
    regex = "^" + re.escape(pattern).replace(r"\#", "§").replace(r"\*", "[^.]+") + "$"
    regex = regex.replace(r"\.§", r"(\..+)?").replace(r"§\.", r"(.+\.)?").replace("§", ".*")
    return re.match(regex, key) is not None


def _route_hint(routes: dict, bindings: list[dict]) -> str:
    key, dest = routes.get("key", ""), routes.get("to", "")
    mine = [x for x in bindings if x["destination"] == dest]
    if not mine:
        return f"Nothing is bound to `{dest}`, so a message with key `{key}` can't reach it."
    return "Its binding keys are " + _fmt_list([x["routing_key"] for x in mine]) + f"; for a topic exchange `*` matches exactly one word and `#` matches zero or more, so `{key}` " + (
        "does match one of them." if any(_topic_match(x["routing_key"], key) for x in mine) else "matches none of them.")


def check_policy(check: dict, b: dict, ctx: dict) -> dict:
    if (p := _pending(ctx, check)):
        return p
    res = _find(_snap(b).get("policies", []), check, "policy", lambda x: f"`{x['name']}` (pattern `{x['pattern']}`)")
    if res["status"] != PASS:
        return res
    queues = {q["name"]: q for q in _snap(b).get("queues", [])}
    name = check.get("where", {}).get("name")
    for qn in check.get("applies_to", []):
        q = queues.get(qn)
        if q is None:
            return result(check, FAIL, f"The policy exists, but there's no queue `{qn}` for it to apply to.")
        if name and q.get("policy") != name:
            return result(check, FAIL, f"`{qn}` is governed by policy `{q.get('policy') or 'none'}`, not `{name}`. Only one policy applies to a queue: the matching one with the highest priority.")
    for qn in check.get("not_applies_to", []):
        q = queues.get(qn)
        if q and name and q.get("policy") == name:
            return result(check, FAIL, f"`{qn}` is governed by `{name}` too; its pattern is broader than it should be.")
    return res


# ------------------------------------------------------------------ messages


def _messages(b: dict, queue: str) -> list[dict] | None:
    return (b.get("messages") or {}).get(queue)


def check_messages(check: dict, b: dict, ctx: dict) -> dict:
    if (p := _pending(ctx, check, "Draining queues once the run finishes…")):
        return p
    queue = check["queue"]
    msgs = _messages(b, queue)
    if msgs is None:
        known = [q["name"] for q in _snap(b).get("queues", [])]
        return result(check, FAIL, f"There's no queue `{queue}` to read messages from." + (f" Queues: {_fmt_list(known)}.{_closest(queue, known)}" if known else "") + (" " + check["hint"] if check.get("hint") else ""))
    where = check.get("where", {})
    hits = [m for m in msgs if _matches(m, where)[0]]
    ok, need = _count_ok(len(hits), check.get("count"))
    if ok:
        return result(check, PASS, check.get("pass", f"`{queue}` held {len(hits)} matching message{'s' if len(hits) != 1 else ''}."))
    if not msgs:
        msg = f"`{queue}` was empty when the run finished; expected {need} matching messages."
    elif not hits:
        msg = f"`{queue}` held {len(msgs)} messages but none matched: the first one's " + _matches(msgs[0], where)[1] + "."
    else:
        msg = f"`{queue}` held {len(hits)} matching messages; expected {need}."
    return result(check, FAIL, msg + (" " + check["hint"] if check.get("hint") else ""))


def check_disjoint(check: dict, b: dict, ctx: dict) -> dict:
    """No value of `field` (default routing_key) shows up in more than one of `queues`: key affinity."""
    if (p := _pending(ctx, check, "Draining queues once the run finishes…")):
        return p
    field_ = check.get("field", "routing_key")
    owner: dict[str, str] = {}
    clashes: list[str] = []
    seen = 0
    for q in check["queues"]:
        for m in _messages(b, q) or []:
            v = str(_get(m, field_))
            seen += 1
            if owner.setdefault(v, q) != q and len(clashes) < 3:
                clashes.append(f"`{v}` in both `{owner[v]}` and `{q}`")
    if not seen:
        return result(check, FAIL, "None of those queues held any messages. " + check.get("hint", ""))
    if clashes:
        return result(check, FAIL, f"The same {field_} landed in more than one queue: {', '.join(clashes)}. " + check.get("hint", ""))
    return result(check, PASS, check.get("pass", f"{len(owner)} distinct {field_}s, each in exactly one queue."))


def _ints(values: list[Any]) -> list[int]:
    out = []
    for v in values:
        try:
            out.append(int(v))
        except (TypeError, ValueError):
            pass
    return out


def check_sequence(check: dict, b: dict, ctx: dict) -> dict:
    """Were all messages 0..n delivered (or applied), how many lost, how many twice, in order?"""
    if (p := _pending(ctx, check, "Collecting…")):
        return p
    field = check.get("field", "seq")
    if check.get("source", "queue") == "ledger":
        entries = [e for e in b.get("ledger", []) if e.get("outcome") == "applied"]
        if "key" in check:
            entries = [e for e in entries if e.get("key") == check["key"]]
        seen = _ints([_get(e, field) if "." in field else (e.get(field) if field in e else _get(e.get("data") or {}, field)) for e in entries])
        where_name = "the ledger"
    else:
        msgs = _messages(b, check["queue"]) or []
        seen = _ints([_get(m.get("json") or {}, field) if m.get("json") is not None else m.get("body") for m in msgs])
        where_name = f"`{check['queue']}`"
    exp = check.get("expect", {})
    lo, hi = int(exp.get("from", 0)), int(exp.get("to", 0))
    expected = set(range(lo, hi + 1))
    seen_set = set(seen)
    lost = sorted(expected - seen_set)
    dupes = len(seen) - len(seen_set)
    problems = []
    max_lost = check.get("lost", 0)
    if len(lost) > max_lost:
        problems.append(f"lost {len(lost)} of {len(expected)} (first missing: {lost[0]}" + (f", {lost[1]}" if len(lost) > 1 else "") + ")")
    if "duplicates" in check and dupes > check["duplicates"]:
        problems.append(f"{dupes} duplicate{'s' if dupes != 1 else ''}")
    if check.get("ordered"):
        inv = sum(1 for a, c in zip(seen, seen[1:]) if c < a)
        if inv:
            problems.append(f"{inv} out-of-order step{'s' if inv != 1 else ''}")
    summary = f"{len(seen_set & expected)} of {len(expected)} arrived in {where_name}, {dupes} duplicate{'s' if dupes != 1 else ''}"
    if problems:
        return result(check, FAIL, f"{summary}: " + "; ".join(problems) + "." + (" " + check["hint"] if check.get("hint") else ""))
    return result(check, PASS, check.get("pass", summary + "."))


# ------------------------------------------------------------------ counters and events

STAT_KEYS = {
    "published": ("publish",),
    "confirmed": ("confirm",),
    "delivered": ("deliver", "deliver_no_ack", "get", "get_no_ack"),
    "redelivered": ("redeliver",),
    "acked": ("ack",),
    "unroutable_dropped": ("drop_unroutable",),
    "returned": ("return_unroutable",),
    "persistent_published": (),
}


def trace_counts(b: dict) -> dict | None:
    """Counts from the firehose: exact, and only the learner's own publishes and deliveries."""
    trace = b.get("trace")
    if not trace:
        return None
    me = b.get("user")
    known = {q["name"] for q in _snap(b).get("queues", [])} | set((b.get("peaks") or {}).get("queues", {}))
    pubs = [r for r in trace if r["kind"] == "publish" and (not me or r["user"] == me)]
    dels = [r for r in trace if r["kind"] == "deliver" and (not me or r["user"] == me)]
    return {
        "published": len(pubs),
        "delivered": len(dels),
        "redelivered": sum(1 for r in dels if r["redelivered"]),
        "unroutable_dropped": sum(1 for r in pubs if not (set(r["routed_queues"]) & known)),
        "persistent_published": sum(1 for r in pubs if r.get("delivery_mode") == 2),
    }


def stat_values(b: dict) -> dict:
    stats = _snap(b).get("stats", {})
    values = {k: sum(int(stats.get(s, 0) or 0) for s in keys) for k, keys in STAT_KEYS.items()}
    exact = trace_counts(b)
    if exact:
        values |= exact
    return values


def check_stats(check: dict, b: dict, ctx: dict) -> dict:
    if (p := _pending(ctx, check, "Counting what went through the broker…")):
        return p
    values = stat_values(b)
    bad = []
    for key in STAT_KEYS:
        if key in check:
            ok, need = _count_ok(values[key], check[key], default_min=0)
            if not ok:
                bad.append(f"{values[key]:,} {key.replace('_', ' ')} ({need} expected)")
    shown = ", ".join(f"{values[k]:,} {k.replace('_', ' ')}" for k in STAT_KEYS if k in check)
    if bad:
        return result(check, FAIL, "In this run: " + "; ".join(bad) + "." + (" " + check["hint"] if check.get("hint") else ""))
    return result(check, PASS, check.get("pass", f"In this run: {shown}."))


def check_events(check: dict, b: dict, ctx: dict) -> dict:
    """Broker events (connection.created, consumer.created, ...) seen during the run."""
    if (p := _pending(ctx, check, "Listening to broker events…")):
        return p
    evs = [e for e in b.get("events", []) if _value_matches(e.get("type"), check["event"])]
    where = check.get("where", {})
    hits = [e for e in evs if _matches(e.get("props", {}), where)[0]]
    ok, need = _count_ok(len(hits), check.get("count"))
    noun = check.get("noun", f"`{check['event']}` events")
    if ok:
        return result(check, PASS, check.get("pass", f"{len(hits)} {noun}."))
    msg = f"Saw {len(hits)} {noun}; expected {need}."
    if evs and not hits and where:
        msg += " The first one's " + _matches(evs[0].get("props", {}), where)[1] + "."
    return result(check, FAIL, msg + (" " + check["hint"] if check.get("hint") else ""))


def check_peak(check: dict, b: dict, ctx: dict) -> dict:
    """The largest value seen while the run was live: connections, channels, a queue's unacked..."""
    if (p := _pending(ctx, check, "Watching the broker while your code runs…")):
        return p
    peaks = b.get("peaks", {})
    bad, seen = [], []
    for key in ("connections", "channels", "consumers"):
        if key in check:
            v = peaks.get(key, 0)
            seen.append(f"{v} {key}")
            ok, need = _count_ok(v, check[key], default_min=0)
            if not ok:
                bad.append(f"{v} {key} at once ({need} expected)")
    q = check.get("queue")
    if q:
        qp = peaks.get("queues", {}).get(q, {})
        for key in ("messages", "ready", "unacked", "consumers"):
            if key in check:
                v = qp.get(key, 0)
                seen.append(f"`{q}` {key} {v}")
                ok, need = _count_ok(v, check[key], default_min=0)
                if not ok:
                    bad.append(f"`{q}` reached {v} {key} ({need} expected)")
    if bad:
        return result(check, FAIL, "While your code ran: " + "; ".join(bad) + "." + (" " + check["hint"] if check.get("hint") else ""))
    return result(check, PASS, check.get("pass", "Peak: " + ", ".join(seen) + "."))


# ------------------------------------------------------------------ ledger (side effects)


def check_ledger(check: dict, b: dict, ctx: dict) -> dict:
    """The ledger records every side effect consumers applied: was each applied once, retried sanely?"""
    if (p := _pending(ctx, check, "Reading the ledger…")):
        return p
    entries = b.get("ledger", [])
    applied = [e for e in entries if e.get("outcome") == "applied"]
    by_id: dict[str, list[dict]] = defaultdict(list)
    for e in applied:
        by_id[str(e["id"])].append(e)
    attempts: dict[str, list[dict]] = defaultdict(list)
    for e in entries:
        attempts[str(e["id"])].append(e)
    spec = check.get("applied", {})
    if "count" in spec:
        ok, need = _count_ok(len(by_id), spec["count"])
        if not ok:
            return result(check, FAIL, f"{len(by_id)} distinct ids were applied; expected {need}." + (" " + check["hint"] if check.get("hint") else ""))
    if spec.get("each_once"):
        twice = {k: v for k, v in by_id.items() if len(v) > 1}
        if twice:
            k, v = next(iter(twice.items()))
            times = " and ".join(f"{e['t'] / 1000:.1f} s" for e in v[:3])
            return result(check, FAIL, f"`{k}` was applied {len(v)} times (at {times}); {len(twice)} id{'s' if len(twice) != 1 else ''} in all were applied more than once." + (" " + check["hint"] if check.get("hint") else ""))
    for i in spec.get("ids", []):
        if str(i) not in by_id:
            return result(check, FAIL, f"`{i}` was never applied." + (" " + check["hint"] if check.get("hint") else ""))
    for i in spec.get("not_ids", []):
        if str(i) in by_id:
            return result(check, FAIL, f"`{i}` was applied, but it should never have been." + (" " + check["hint"] if check.get("hint") else ""))
    att = check.get("attempts", {})
    if "max" in att:
        worst = max(attempts.items(), key=lambda kv: len(kv[1]), default=(None, []))
        if len(worst[1]) > att["max"]:
            return result(check, FAIL, f"`{worst[0]}` was attempted {len(worst[1])} times; at most {att['max']} allowed." + (" " + check["hint"] if check.get("hint") else ""))
    if "min_gap_ms" in att:
        for k, v in attempts.items():
            ts = sorted(e["t"] for e in v)
            gaps = [c - a for a, c in zip(ts, ts[1:])]
            if gaps and min(gaps) < att["min_gap_ms"]:
                return result(check, FAIL, f"`{k}` was retried {min(gaps):.0f} ms after a failure; wait at least {att['min_gap_ms']} ms between attempts." + (" " + check["hint"] if check.get("hint") else ""))
    if check.get("order_by_key"):
        per_key: dict[str, list[int]] = defaultdict(list)
        for e in applied:
            per_key[str(e.get("key"))].append(int(e.get("seq", 0)))
        for k, seqs in per_key.items():
            if any(c < a for a, c in zip(seqs, seqs[1:])):
                return result(check, FAIL, f"Updates for `{k}` were applied out of order: {seqs[:8]}." + (" " + check["hint"] if check.get("hint") else ""))
    failed = sum(1 for e in entries if e.get("outcome") != "applied")
    return result(check, PASS, check.get("pass", f"{len(by_id)} ids applied, {len(applied)} applications, {failed} failed attempts."))


# ------------------------------------------------------------------ cluster


def check_node(check: dict, b: dict, ctx: dict) -> dict:
    if (p := _pending(ctx, check)):
        return p
    nodes = b.get("nodes") or []
    want = check.get("node")
    pool = [n for n in nodes if not want or n["name"].split("@")[-1] == want or n["name"] == want]
    if not pool:
        return result(check, FAIL, f"No node `{want}` in the cluster. Nodes: {_fmt_list([n['name'] for n in nodes])}.")
    where = check.get("where", {})
    for n in pool:
        ok, why = _matches(n, where)
        if not ok:
            return result(check, FAIL, f"`{n['name']}`: {why}." + (" " + check["hint"] if check.get("hint") else ""))
    if "members" in check:
        ok, need = _count_ok(sum(1 for n in nodes if n.get("running")), check["members"])
        if not ok:
            return result(check, FAIL, f"{sum(1 for n in nodes if n.get('running'))} running members; expected {need}.")
    return result(check, PASS, check.get("pass", f"{_fmt_list([n['name'] for n in pool])} as expected."))


def check_console(check: dict, b: dict, ctx: dict) -> dict:
    """Commands the learner ran in the console: did they run it, did it work, did they look first?"""
    history = b.get("console") or []
    rx = re.compile(check["regex"])
    hits = [h for h in history if rx.search(h.get("line", "")) and (not check.get("succeeded", True) or h.get("code") == 0)]
    ok, need = _count_ok(len(hits), check.get("count"))
    if not ok:
        tried = [h for h in history if rx.search(h.get("line", ""))]
        if tried and not hits:
            return result(check, FAIL, f"You ran `{tried[-1]['line']}` but it failed: {tried[-1]['output'].strip().splitlines()[-1][:200] if tried[-1]['output'].strip() else 'exit code ' + str(tried[-1]['code'])}")
        return result(check, FAIL, check.get("hint", f"Expected {need} command{'s' if need != 'at least 1' else ''} matching `{check['regex']}` in the console."))
    if "before" in check:
        first = hits[0]
        before = re.compile(check["before"])
        later = [h for h in history if before.search(h.get("line", "")) and h["t"] < first["t"]]
        if later:
            return result(check, FAIL, check.get("hint_order", f"You ran `{later[0]['line']}` before `{first['line']}`. Look before you act."))
    if "output_regex" in check and not any(re.search(check["output_regex"], h.get("output", "")) for h in hits):
        return result(check, FAIL, check.get("hint", "The command ran, but its output doesn't show what this step is after."))
    return result(check, PASS, check.get("pass", f"Ran `{hits[-1]['line']}`." if hits else "No such command was run."))


def check_access(check: dict, b: dict, ctx: dict) -> dict:
    """The lab tried each action as the user; did the broker allow exactly what it should?"""
    results = (b.get("access") or {}).get(check["id"])
    if results is None:
        return result(check, PENDING, "Trying the actions as the user…")
    for r in results:
        if r["outcome"] != r["expect"]:
            verb = {"publish": "publish to", "declare_queue": "declare queue", "consume": "read from", "declare_exchange": "declare exchange", "bind": "bind queue", "connect": "connect to"}[r["action"]]
            if r["expect"] == "ok":
                return result(check, FAIL, f"`{str(check.get('user')).replace('$VHOST', b.get('vhost', ''))}` could not {verb} `{r['target']}`: {r['detail']}." + (" " + check["hint"] if check.get("hint") else ""))
            return result(check, FAIL, f"`{str(check.get('user')).replace('$VHOST', b.get('vhost', ''))}` was allowed to {verb} `{r['target']}`, which it shouldn't be." + (" " + check["hint"] if check.get("hint") else ""))
    return result(check, PASS, check.get("pass", f"`{check.get('user')}` can do exactly what it should."))


# ----------------------------------------------------------------- output


def check_output(check: dict, t: dict, ctx: dict) -> dict:
    text = "\n".join(line["text"] for line in ctx.get("output", []) if line.get("stream") == "stdout")
    if "contains" in check and check["contains"] not in text:
        return result(check, FAIL, f"Output doesn't contain `{check['contains']}`." + (" " + check["hint"] if check.get("hint") else ""))
    if "regex" in check and not re.search(check["regex"], text, re.M):
        return result(check, FAIL, "Output didn't match the expected pattern." + (" " + check["hint"] if check.get("hint") else ""))
    return result(check, PASS, check.get("pass", "Output looks right."))


def check_exit(check: dict, t: dict, ctx: dict) -> dict:
    code = ctx.get("exit_code")
    if code is None:
        return result(check, PENDING, "Still running.")
    return result(check, PASS if code == 0 else FAIL, "Program finished cleanly." if code == 0 else f"Program exited with code {code}.")


CHECKS: dict[str, Callable[[dict, dict, dict], dict]] = {
    "queue": check_queue,
    "spread": check_spread,
    "disjoint": check_disjoint,
    "exchange": check_exchange,
    "binding": check_binding,
    "policy": check_policy,
    "messages": check_messages,
    "sequence": check_sequence,
    "stats": check_stats,
    "events": check_events,
    "peak": check_peak,
    "ledger": check_ledger,
    "node": check_node,
    "console": check_console,
    "access": check_access,
    "output": check_output,
    "exit": check_exit,
}

# Check types evaluated elsewhere (backend queries, quiz answers, adapter verifications).
DEFERRED = {"query", "answer", "backend"}


def evaluate(checks: list[dict], broker: dict, ctx: dict) -> list[dict]:
    out = []
    for c in checks:
        fn = CHECKS.get(c["type"])
        if fn is None:
            if c["type"] not in DEFERRED:
                out.append(result(c, FAIL, f"Unknown check type `{c['type']}`."))
            continue
        try:
            out.append(fn(c, broker, ctx))
        except Exception as e:  # a bad check definition shouldn't crash a run
            out.append(result(c, FAIL, f"Check error: {e}"))
    return out


def register(name: str):
    """Decorator for plugins that add check types."""

    def deco(fn: Callable[[dict, dict, dict], dict]):
        CHECKS[name] = fn
        return fn

    return deco
