"""Matching helpers shared by check types: compare observed objects to expectations and
explain the nearest miss in prose."""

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
NESTED = {"values", "labels", "annotations", "data", "spec", "status", "metadata"}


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
        msg = f"No {kind}s at all."
    elif not named and name_key in where and isinstance(where[name_key], str) and not where[name_key].startswith("~"):
        msg = f"No {kind} named `{where[name_key]}`. Found {_fmt_list([str(i.get(name_key)) for i in items])}.{_closest(where[name_key], [str(i.get(name_key)) for i in items])}"
    else:
        reason = _matches(pool[0], where)[1]
        msg = f"{kind.capitalize()} {label(pool[0])}: {reason}." if reason else f"Found {len(hits)} matching {kind}s; expected {need}."
    if check.get("hint"):
        msg += " " + check["hint"]
    return result(check, FAIL, msg)


