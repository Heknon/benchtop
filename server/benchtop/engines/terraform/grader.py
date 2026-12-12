"""Grade a workspace against a lesson's checks.

Observations are gathered lazily and cached per grading pass, so a lesson that only checks
the cluster never runs `terraform plan`, and five plan checks share one plan:

* plan     `terraform plan -lock=false -out` + `terraform show -json` (per set of `vars`)
* state    `terraform show -json` of the current state
* outputs  `terraform output -json`
* k8s      objects read with the lab's credentials
* http     requests through the OpenShift router
* probe    a command run in a scratch copy of the workspace
* test     `terraform test` against module variants
* files, console, exit, output   the workspace, its console history and the last Run

Every failure says what was seen, so the learner gets a direction, not a red cross.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import shlex
import uuid
from typing import Any, Awaitable, Callable

from .lessons import Lesson, expand
from .matching import PASS, FAIL, PENDING, _closest, _count_ok, _describe, _fmt_list, _show, _value_matches, result

log = logging.getLogger("benchtop.terraform.grader")

CheckFn = Callable[[dict, "Grade"], Awaitable[dict]]
CHECKS: dict[str, CheckFn] = {}
DEFERRED = {"quiz", "command"}  # graded through answers, not workspace observations


def register(name: str):
    def deco(fn: CheckFn) -> CheckFn:
        CHECKS[name] = fn
        return fn
    return deco


def hint(check: dict, msg: str) -> str:
    return msg + (" " + check["hint"] if check.get("hint") else "")


# ------------------------------------------------------------------ paths

_TOKEN = re.compile(r'\["([^"]*)"\]|\[(\d+)\]|([^.\[\]]+)')


def path_get(obj: Any, path: str) -> Any:
    """`spec.template.spec.containers[0].image`, `metadata.annotations["openshift.io/sa.scc.uid-range"]`."""
    cur = obj
    for key, idx, name in _TOKEN.findall(path):
        part = key or idx or name
        if isinstance(cur, dict):
            cur = cur.get(part)
        elif isinstance(cur, list) and part.isdigit():
            i = int(part)
            cur = cur[i] if i < len(cur) else None
        else:
            return None
        if cur is None:
            return None
    return cur


def glob_rx(pattern: str) -> re.Pattern:
    return re.compile("^" + re.escape(pattern).replace(r"\*", ".*") + "$")


def matches(obj: dict, where: dict) -> tuple[bool, str]:
    """Every `path: expected` in where holds for obj; else the first mismatch, in prose."""
    for key, expected in (where or {}).items():
        if key == "address" and isinstance(expected, str) and "*" in expected:
            if not glob_rx(expected).match(obj.get("address", "")):
                return False, f"address is `{obj.get('address')}`"
            continue
        if isinstance(expected, dict) and key in ("values", "after", "before", "expect"):
            for k, v in expected.items():
                ok, why = _one(path_get(obj.get(key) or {}, k), v, f"{key}.{k}" if key != "expect" else k)
                if not ok:
                    return False, why
            continue
        ok, why = _one(path_get(obj, key), expected, key)
        if not ok:
            return False, why
    return True, ""


def _one(actual: Any, expected: Any, label: str) -> tuple[bool, str]:
    if expected is None:
        return (actual is None), f"`{label}` is `{_short(actual)}`, expected it unset"
    if isinstance(expected, dict) and ("in" in expected or "absent" in expected or "contains" in expected or "len" in expected):
        if "absent" in expected:
            if expected["absent"]:
                return actual is None, f"`{label}` is `{_short(actual)}`, expected it unset"
            return actual is not None, f"`{label}` is not set"
        if "in" in expected:
            return actual in expected["in"], f"`{label}` is `{_short(actual)}`, expected one of {expected['in']}"
        if "contains" in expected:
            ok = isinstance(actual, (list, str, dict)) and expected["contains"] in actual
            return ok, f"`{label}` is `{_short(actual)}`, expected it to contain `{expected['contains']}`"
        if "len" in expected:
            n = len(actual) if isinstance(actual, (list, dict, str)) else -1
            ok, need = _count_ok(n, expected["len"], 0)
            return ok, f"`{label}` has {max(n, 0)} entries, expected {need or expected['len']}"
    if isinstance(expected, list):
        ok = isinstance(actual, list) and sorted(map(str, actual)) == sorted(map(str, expected))
        return ok, f"`{label}` is `{_short(actual)}`, expected `{expected}`"
    if actual is None:
        return False, f"`{label}` is not set, expected {_describe(expected)}"
    if isinstance(expected, (int, float)) and not isinstance(expected, bool) and isinstance(actual, str):
        try:  # Kubernetes and Terraform both stringify numbers in places
            actual = float(actual)
        except ValueError:
            pass
    return _value_matches(actual, expected), f"`{label}` is `{_short(actual)}`, expected {_describe(expected)}"


def _short(v: Any) -> str:
    s = json.dumps(v) if isinstance(v, (dict, list)) else str(v)
    return s if len(s) < 120 else s[:117] + "..."


# ------------------------------------------------------------------ plan / state helpers


def action_of(actions: list[str]) -> str:
    a = list(actions or [])
    if a == ["no-op"]:
        return "no-op"
    if "create" in a and "delete" in a:
        return "replace"
    return a[0] if a else "no-op"


def plan_changes(plan: dict) -> list[dict]:
    out = []
    for rc in plan.get("resource_changes") or []:
        ch = rc.get("change") or {}
        acts = ch.get("actions") or []
        out.append({
            "address": rc.get("address"), "type": rc.get("type"), "name": rc.get("name"), "mode": rc.get("mode"),
            "module": rc.get("module_address", ""), "index": rc.get("index"),
            "actions": acts, "action": action_of(acts),
            "replace_order": ("create-first" if acts[:1] == ["create"] else "delete-first") if action_of(acts) == "replace" else None,
            "previous_address": rc.get("previous_address"),
            "importing": bool(ch.get("importing")), "action_reason": rc.get("action_reason"),
            "replace_paths": ch.get("replace_paths"), "before": ch.get("before"), "after": ch.get("after"),
        })
    return out


def state_resources(module: dict | None, out: list | None = None) -> list[dict]:
    out = [] if out is None else out
    if not module:
        return out
    for r in module.get("resources") or []:
        out.append({k: r.get(k) for k in ("address", "type", "name", "index", "mode", "values", "provider_name")} | {"module": module.get("address", "")})
    for child in module.get("child_modules") or []:
        state_resources(child, out)
    return out


def counts(changes: list[dict]) -> dict:
    c = {"create": 0, "update": 0, "delete": 0, "replace": 0, "read": 0, "no-op": 0}
    for ch in changes:
        c[ch["action"]] = c.get(ch["action"], 0) + 1
    if any(ch["importing"] for ch in changes):
        c["import"] = sum(1 for ch in changes if ch["importing"])
    if any(ch["previous_address"] for ch in changes):
        c["move"] = sum(1 for ch in changes if ch["previous_address"])
    return c


def describe_changes(changes: list[dict], limit: int = 6) -> str:
    real = [c for c in changes if c["action"] not in ("no-op", "read")]
    if not real:
        return "no changes"
    parts = [f"{c['action']} `{c['address']}`" + (f" (was `{c['previous_address']}`)" if c["previous_address"] else "") for c in real[:limit]]
    return ", ".join(parts) + (f" and {len(real) - limit} more" if len(real) > limit else "")


def first_error(text: str) -> str:
    lines = [l.strip() for l in text.splitlines()]
    for i, l in enumerate(lines):
        if l.startswith("Error:") or l.startswith("│ Error:"):
            msg = l.replace("│", "").strip()
            nxt = next((x.replace("│", "").strip() for x in lines[i + 1:i + 6] if x.replace("│", "").strip() and not x.replace("│", "").strip().startswith("on ")), "")
            return (msg + (" " + nxt if nxt else ""))[:300]
    tail = [l for l in lines if l][-1:] or ["(no output)"]
    return tail[0][:300]


# ------------------------------------------------------------------ the grading pass


class Grade:
    """One grading pass: lazily gathered, cached observations for one workspace."""

    def __init__(self, lab, ws: str, lesson: Lesson, job=None):
        self.lab = lab
        self.ws = ws
        self.lesson = lesson
        self.job = job
        self.values = lab.workspaces.values(ws)
        self._cache: dict[str, Any] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self.observed: dict[str, Any] = {}

    def say(self, text: str) -> None:
        if self.job:
            self.job.line(text, "grader")

    async def _once(self, key: str, make: Callable[[], Awaitable[Any]]) -> Any:
        lock = self._locks.setdefault(key, asyncio.Lock())
        async with lock:
            if key not in self._cache:
                self._cache[key] = await make()
            return self._cache[key]

    async def sh(self, command: str, *, cwd: str = "", timeout: float = 180) -> tuple[int, str, str]:
        return await self.lab.runner.run(self.ws, command, self.lab.workspaces.env(self.ws), cwd=cwd, timeout=timeout)

    async def json(self, command: str, *, cwd: str = "") -> tuple[int, Any, str]:
        """Run a command that prints JSON; read it from a file (output lines are length-limited)."""
        out_file = f".lab/out-{uuid.uuid4().hex[:8]}.json"
        code, _, err = await self.sh(f"mkdir -p .lab && {command} > {out_file}", cwd=cwd)
        if code != 0:
            return code, None, err
        path = self.lab.workspaces.dir(self.ws) / cwd / out_file
        text = path.read_text()
        path.unlink(missing_ok=True)
        return 0, (json.loads(text) if text.strip() else {}), err

    async def init(self, cwd: str = "") -> tuple[int, str]:
        async def go():
            d = self.lab.workspaces.dir(self.ws) / cwd
            if (d / ".terraform").exists() and (d / ".terraform.lock.hcl").exists():
                return 0, ""
            self.say("terraform init (for grading)")
            code, out, err = await self.sh("terraform init -input=false -no-color", cwd=cwd)
            return code, (err or out)
        return await self._once(f"init:{cwd}", go)

    async def plan(self, vars: dict | None = None, var_files: list[str] | None = None) -> dict:
        key = "plan:" + json.dumps([vars or {}, var_files or []], sort_keys=True)

        async def go():
            code, err = await self.init()
            if code != 0:
                return {"ok": False, "error": first_error(err), "changes": [], "exit": code}
            args = "".join(f" -var {shlex.quote(f'{k}={v if isinstance(v, str) else json.dumps(v)}')}" for k, v in (vars or {}).items())
            args += "".join(f" -var-file={shlex.quote(f)}" for f in var_files or [])
            self.say("terraform plan (for grading)" + (f" with{args}" if args else ""))
            code, out, err = await self.sh(f"mkdir -p .lab && terraform plan -lock=false -input=false -no-color -detailed-exitcode -out=.lab/grade.tfplan{args}")
            if code == 1:
                return {"ok": False, "error": first_error(err or out), "changes": [], "exit": code, "text": (err or out)[-4000:]}
            code2, plan, err2 = await self.json("terraform show -json .lab/grade.tfplan")
            if code2 != 0:
                return {"ok": False, "error": first_error(err2), "changes": [], "exit": code2}
            changes = plan_changes(plan)
            out_changes = {k: action_of((v or {}).get("actions")) for k, v in (plan.get("output_changes") or {}).items()}
            p = {"ok": True, "changes": changes, "counts": counts(changes), "outputs": out_changes, "exit": code, "text": out[-4000:]}
            self.observed.setdefault("plans", []).append({"vars": vars or {}, "counts": p["counts"], "changes": [
                {k: c[k] for k in ("address", "action", "previous_address", "importing", "replace_order", "action_reason")} for c in changes if c["action"] != "no-op"]})
            return p
        return await self._once(key, go)

    async def state(self) -> dict:
        async def go():
            code, err = await self.init()
            if code != 0:
                return {"ok": False, "error": first_error(err), "resources": []}
            code, data, err = await self.json("terraform show -json -no-color")
            if code != 0:
                return {"ok": False, "error": first_error(err), "resources": []}
            res = state_resources((data.get("values") or {}).get("root_module"))
            self.observed["state"] = [{"address": r["address"], "type": r["type"]} for r in res]
            return {"ok": True, "resources": res, "outputs": {k: v.get("value") for k, v in ((data.get("values") or {}).get("outputs") or {}).items()}}
        return await self._once("state", go)

    async def outputs(self) -> dict:
        st = await self.state()
        return st

    async def objects(self, kind: str, namespace: str | None, name: str | None, selector: str | None) -> list[dict]:
        key = f"k8s:{kind}:{namespace}:{name}:{selector}"

        async def go():
            if name:
                obj = await self.lab.cluster.get(kind, name, namespace)
                return [obj] if obj else []
            return await self.lab.cluster.list(kind, namespace, selector)
        return await self._once(key, go)

    async def probe(self, command: str, timeout: float = 180) -> tuple[int, str]:
        key = f"probe:{command}"

        async def go():
            self.say(f"probe: {command}")
            # The copy shares the workspace's .terraform (providers, modules, backend settings):
            # Terraform refuses a copied provider directory.
            # Nested root configurations (envs/prod, crds/) get the same treatment.
            prep = ("rm -rf .lab/probe && mkdir -p .lab/probe && "
                    "tar --exclude=./.lab --exclude=./.home --exclude=.terraform -cf - . | tar -C .lab/probe -xf - && "
                    "find . \\( -path ./.lab -o -path ./.home \\) -prune -o -type d -name .terraform -print | "
                    "while read -r d; do ln -s \"$PWD/${d#./}\" \".lab/probe/${d#./}\"; done")
            code, out, err = await self.sh(prep)
            if code != 0:
                return -1, err
            code, out, err = await self.sh(command, cwd=".lab/probe", timeout=timeout)
            return code, (out + "\n" + err).strip()
        return await self._once(key, go)

    async def variant(self, name: str, src: str) -> tuple[int, str]:
        """`terraform test` with the module files replaced by a variant from the lesson."""
        key = f"variant:{name}"

        async def go():
            vdir = self.lesson.path / src
            files = {str(p.relative_to(vdir)): p.read_text() for p in vdir.rglob("*") if p.is_file()}
            target = f".lab/variant-{re.sub(r'[^a-z0-9-]', '-', name.lower())}"
            prep = (f"rm -rf {target} && mkdir -p {target} && "
                    f"tar --exclude=./.lab --exclude=./.home --exclude=./.terraform --exclude='./terraform.tfstate*' -cf - . | tar -C {target} -xf - && "
                    f"find {target} -maxdepth 1 -name '*.tf' -delete")
            code, out, err = await self.sh(prep)
            if code != 0:
                return -1, err
            d = self.lab.workspaces.dir(self.ws) / target
            for rel, text in files.items():
                (d / rel).parent.mkdir(parents=True, exist_ok=True)
                (d / rel).write_text(text)
            self.say(f"terraform test against variant {name}")
            code, out, err = await self.sh("terraform init -backend=false -input=false -no-color >/dev/null && terraform test -no-color", cwd=target, timeout=240)
            return code, (out + "\n" + err).strip()
        return await self._once(key, go)


async def evaluate(lab, ws: str, lesson: Lesson, job=None, only: list[str] | None = None) -> tuple[list[dict], dict]:
    g = Grade(lab, ws, lesson, job)
    checks = [expand(c, g.values) for c in lesson.checks if not only or c["id"] in only]

    async def one(c: dict) -> dict | None:
        fn = CHECKS.get(c["type"])
        if fn is None:
            return None if c["type"] in DEFERRED else result(c, FAIL, f"Unknown check type `{c['type']}`.")
        try:
            return await fn(c, g)
        except Exception as e:  # a bad check definition or a lab hiccup shouldn't crash grading
            log.exception("check %s failed", c.get("id"))
            return result(c, FAIL, f"Check error: {e}")

    # Terraform commands in one workspace must not overlap; cluster and HTTP reads can.
    tf_types = {"plan", "state", "outputs", "probe", "test"}
    out: dict[str, dict] = {}
    for c in [c for c in checks if c["type"] in tf_types]:
        r = await one(c)
        if r:
            out[c["id"]] = r
    rest = [c for c in checks if c["type"] not in tf_types]
    for c, r in zip(rest, await asyncio.gather(*(one(c) for c in rest))):
        if r:
            out[c["id"]] = r
    ordered = [out[c["id"]] for c in checks if c["id"] in out]
    return ordered, g.observed


# ------------------------------------------------------------------ check types


@register("plan")
async def check_plan(c: dict, g: Grade) -> dict:
    p = await g.plan(c.get("vars"), c.get("var_files"))
    if not p["ok"]:
        if c.get("fails"):
            rx = c.get("error_regex")
            if rx and not re.search(rx, p.get("text", "") + p["error"], re.S | re.I):
                return result(c, FAIL, hint(c, f"The plan failed, but not for the expected reason: {p['error']}"))
            return result(c, PASS, c.get("pass", f"The plan is rejected: {p['error']}"))
        return result(c, FAIL, hint(c, f"`terraform plan` failed: {p['error']}"))
    if c.get("fails"):
        return result(c, FAIL, hint(c, f"The plan succeeded ({describe_changes(p['changes'])}); it should have been rejected."))
    changes = p["changes"]
    if c.get("no_changes"):
        real = [x for x in changes if x["action"] not in ("no-op", "read")]
        moves = [x for x in changes if x["previous_address"] and x["action"] == "no-op"]
        if real or (moves and not c.get("allow_moves", True)):
            return result(c, FAIL, hint(c, f"The plan still wants to change things: {describe_changes(changes)}."))
        return result(c, PASS, c.get("pass", "The plan has no changes: configuration, state and cluster agree."))
    for action, limit in (c.get("max") or {}).items():
        n = p["counts"].get(action, 0)
        if n > limit:
            hits = [x["address"] for x in changes if x["action"] == action or (action == "import" and x["importing"]) or (action == "move" and x["previous_address"])]
            return result(c, FAIL, hint(c, f"The plan would {action} {_fmt_list(hits, 4)}; expected at most {limit}."))
    for action, need in (c.get("min") or {}).items():
        n = p["counts"].get(action, 0)
        if n < need:
            return result(c, FAIL, hint(c, f"Expected the plan to {action} at least {need}; it has {describe_changes(changes)}."))
    if "where" in c:
        where = c["where"]
        hits = [x for x in changes if matches(x, where)[0]]
        ok, need = _count_ok(len(hits), c.get("count"))
        if not ok:
            pool = [x for x in changes if "address" not in where or matches(x, {"address": where["address"]})[0]]
            if not pool:
                addr = where.get("address", where.get("type", "?"))
                msg = f"The plan has nothing at `{addr}`; it has {describe_changes(changes)}."
                msg += _closest(str(addr), [x["address"] for x in changes])
            elif hits:
                msg = f"Found {len(hits)} matching changes ({_fmt_list([h['address'] for h in hits], 4)}); expected {need}."
            else:
                msg = f"`{pool[0]['address']}`: {matches(pool[0], where)[1]}."
            return result(c, FAIL, hint(c, msg))
        if "output" in c:
            pass
    for name, action in (c.get("outputs") or {}).items():
        got = p["outputs"].get(name)
        if got != action:
            return result(c, FAIL, hint(c, f"Output `{name}` would {got or 'not change'}; expected {action}."))
    return result(c, PASS, c.get("pass", f"The plan: {describe_changes(changes)}."))


@register("state")
async def check_state(c: dict, g: Grade) -> dict:
    st = await g.state()
    if not st["ok"]:
        return result(c, FAIL, hint(c, f"Could not read state: {st['error']}"))
    res = st["resources"]
    where = c.get("where") or {}
    hits = [r for r in res if matches(r, where)[0]]
    if c.get("absent"):
        if hits:
            return result(c, FAIL, hint(c, f"State still holds {_fmt_list([h['address'] for h in hits], 4)}."))
        return result(c, PASS, c.get("pass", "Not in state, as intended."))
    ok, need = _count_ok(len(hits), c.get("count"))
    if ok:
        return result(c, PASS, c.get("pass", f"State holds {_fmt_list([h['address'] for h in hits], 4)}."))
    if not res:
        return result(c, FAIL, hint(c, "State is empty. Has `terraform apply` run in this workspace?"))
    pool = [r for r in res if "address" not in where or matches(r, {"address": where["address"]})[0]] or \
           [r for r in res if "type" in where and r["type"] == where["type"]]
    if hits:
        msg = f"State has {len(hits)} matching ({_fmt_list([h['address'] for h in hits], 4)}); expected {need}."
    elif pool:
        msg = f"`{pool[0]['address']}`: {matches(pool[0], where)[1]}."
    else:
        target = where.get("address", where.get("type", "?"))
        msg = f"No `{target}` in state. State holds {_fmt_list([r['address'] for r in res], 5)}." + _closest(str(target), [r["address"] for r in res])
    return result(c, FAIL, hint(c, msg))


@register("outputs")
async def check_outputs(c: dict, g: Grade) -> dict:
    st = await g.state()
    if not st["ok"]:
        return result(c, FAIL, hint(c, f"Could not read outputs: {st['error']}"))
    outs = st["outputs"]
    for name, expected in (c.get("equals") or {}).items():
        if name not in outs:
            return result(c, FAIL, hint(c, f"No output `{name}`. Outputs: {_fmt_list(list(outs)) or 'none'}." + _closest(name, list(outs))))
        got = outs[name]
        ok = got == expected if isinstance(expected, (dict, list)) else _one(got, expected, name)[0]
        if not ok:
            return result(c, FAIL, hint(c, f"Output `{name}` is `{_short(got)}`, expected `{_short(expected)}`."))
    for name, keys in (c.get("keys") or {}).items():
        got = outs.get(name)
        if not isinstance(got, dict):
            return result(c, FAIL, hint(c, f"Output `{name}` is `{_short(got)}`, expected a map."))
        missing = [k for k in keys if k not in got]
        if missing or len(got) != len(keys):
            return result(c, FAIL, hint(c, f"`{name}` has keys {_fmt_list(sorted(got))}; expected {_fmt_list(keys)}."))
    for name in c.get("present") or []:
        if name not in outs:
            return result(c, FAIL, hint(c, f"No output `{name}`. Outputs: {_fmt_list(list(outs)) or 'none'}."))
    return result(c, PASS, c.get("pass", "Outputs match."))


def _label(o: dict) -> str:
    m = o.get("metadata", {})
    return f"{o.get('kind', '')} `{(m.get('namespace') + '/') if m.get('namespace') else ''}{m.get('name')}`"


@register("k8s")
async def check_k8s(c: dict, g: Grade) -> dict:
    kind, ns, name, sel = c["kind"], c.get("namespace"), c.get("name"), c.get("selector")
    objs = await g.objects(kind, ns, name, sel)
    if c.get("absent"):
        if objs:
            return result(c, FAIL, hint(c, f"{_label(objs[0])} still exists."))
        return result(c, PASS, c.get("pass", f"No {kind} {name or sel or ''} in `{ns}`, as intended."))
    if not objs:
        where = f" in namespace `{ns}`" if ns else ""
        return result(c, FAIL, hint(c, f"No {kind} {'`' + name + '`' if name else 'matching ' + (sel or '')}{where}."))
    expect = c.get("expect") or {}
    hits = [o for o in objs if matches({"expect": o}, {"expect": expect})[0]] if expect else objs
    ok, need = _count_ok(len(hits), c.get("count"), 1)
    if not ok:
        if hits and need.startswith("at most"):
            return result(c, FAIL, hint(c, f"{len(hits)} {kind}s match; expected {need}."))
        why = matches({"expect": objs[0]}, {"expect": expect})[1]
        msg = f"{_label(objs[0])}: {why}."
        if c.get("events") and ns:
            ev = [e for e in await g.lab.cluster.events(ns) if e["type"] == "Warning"][-1:]
            if ev:
                msg += f" Latest warning: {ev[0]['reason']}: {ev[0]['message'][:200]}"
        return result(c, FAIL, hint(c, msg))
    if "same_uid" in c:
        st = g.lab.workspaces.state(g.ws).get("remembered") or {}
        key = f"{kind}/{ns or ''}/{name}"
        before = st.get(key)
        now = hits[0]["metadata"]["uid"]
        if before is None:
            return result(c, FAIL, f"The lab has no record of {kind} `{name}` from setup. Set the lesson up again.")
        if c["same_uid"] and before != now:
            return result(c, FAIL, hint(c, f"{_label(hits[0])} was deleted and created again (its uid changed). It should have been kept."))
        if not c["same_uid"] and before == now:
            return result(c, FAIL, hint(c, f"{_label(hits[0])} is still the original object; expected it to be replaced."))
    g.observed.setdefault("objects", []).append(_label(hits[0]))
    return result(c, PASS, c.get("pass", f"{_label(hits[0])} looks right."))


@register("http")
async def check_http(c: dict, g: Grade) -> dict:
    host, path = c["host"], c.get("path", "/")
    want = c.get("status", 200)
    tries = int(c.get("retries", 10))
    r = {}
    for i in range(tries):
        r = await g.lab.cluster.http(host, path, c.get("scheme", "http"))
        if r["status"] == want and (not c.get("contains") or c["contains"] in r["body"]):
            g.observed.setdefault("http", []).append({"host": host, "status": r["status"], "ms": r["ms"]})
            return result(c, PASS, c.get("pass", f"`{host}{path}` answered {r['status']} through the router."))
        await asyncio.sleep(1.5)
    g.observed.setdefault("http", []).append({"host": host, "status": r.get("status"), "ms": r.get("ms")})
    if r.get("error"):
        return result(c, FAIL, hint(c, f"Could not reach the router for `{host}`: {r['error']}."))
    if r["status"] == 503:
        return result(c, FAIL, hint(c, f"The router answered 503 for `{host}`: it has no Route for that host, or the Route has no ready endpoint on its target port."))
    if r["status"] == want and c.get("contains"):
        return result(c, FAIL, hint(c, f"`{host}{path}` answered {r['status']}, but the body doesn't contain `{c['contains']}`: {r['body'][:120]!r}"))
    return result(c, FAIL, hint(c, f"`{host}{path}` answered {r['status']}, expected {want}."))


@register("probe")
async def check_probe(c: dict, g: Grade) -> dict:
    code, out = await g.probe(c["run"], timeout=c.get("timeout", 180))
    exp = c.get("exit", 0)
    ok_exit = (code != 0) if exp == "nonzero" else (code == exp)
    tail = first_error(out) if code != 0 else (out.strip().splitlines() or [""])[-1][:200]
    if not ok_exit:
        if exp == "nonzero" or (isinstance(exp, int) and exp != 0 and code == 0):
            return result(c, FAIL, hint(c, c.get("fail", f"`{c['run']}` succeeded; it should have failed.")))
        return result(c, FAIL, hint(c, c.get("fail", f"`{c['run']}` exited {code}: {tail}")))
    if c.get("output_regex") and not re.search(c["output_regex"], out, re.M | re.S):
        return result(c, FAIL, hint(c, c.get("fail", f"`{c['run']}` ran, but its output doesn't show what this goal is after. Last line: {tail}")))
    if c.get("not_output_regex") and re.search(c["not_output_regex"], out, re.M | re.S):
        m = re.search(c["not_output_regex"], out, re.M | re.S)
        return result(c, FAIL, hint(c, c.get("fail", f"`{c['run']}` printed `{m.group(0)[:120]}`.")))
    return result(c, PASS, c.get("pass", f"`{c['run']}` behaved as expected."))


@register("test")
async def check_test(c: dict, g: Grade) -> dict:
    for v in c.get("variants") or []:
        code, out = await g.variant(v["name"], v["dir"])
        want_pass = v.get("expect", "pass") == "pass"
        summary = next((l for l in reversed(out.splitlines()) if re.search(r"\d+ passed|\d+ failed|Success!|Failure!", l)), first_error(out))
        if want_pass and code != 0:
            return result(c, FAIL, hint(c, v.get("fail", f"`terraform test` fails against `{v['name']}`, which is correct: {summary}")))
        if not want_pass and code == 0:
            return result(c, FAIL, hint(c, v.get("fail", f"Your tests pass against `{v['name']}`, a broken module ({v.get('why', 'see the lesson')}). Add a run that catches it.")))
    return result(c, PASS, c.get("pass", "Your tests pass on the real module and catch every broken variant."))


@register("files")
async def check_files(c: dict, g: Grade) -> dict:
    p = g.lab.workspaces.dir(g.ws) / c["path"]
    if c.get("absent"):
        return result(c, FAIL if p.exists() else PASS, hint(c, f"`{c['path']}` still exists.") if p.exists() else c.get("pass", f"`{c['path']}` is gone."))
    if not p.is_file():
        return result(c, FAIL, hint(c, f"There is no `{c['path']}` in the workspace."))
    text = p.read_text(errors="replace")
    if c.get("regex") and not re.search(c["regex"], text, re.M):
        return result(c, FAIL, hint(c, c.get("fail", f"`{c['path']}` doesn't contain what this goal needs.")))
    if c.get("not_regex") and re.search(c["not_regex"], text, re.M):
        return result(c, FAIL, hint(c, c.get("fail", f"`{c['path']}` still contains `{re.search(c['not_regex'], text, re.M).group(0)[:80]}`.")))
    if c.get("json"):
        try:
            data = json.loads(text)
        except ValueError:
            return result(c, FAIL, f"`{c['path']}` is not JSON.")
        ok, why = matches({"expect": data}, {"expect": c["json"]})
        if not ok:
            return result(c, FAIL, hint(c, f"`{c['path']}`: {why}."))
    return result(c, PASS, c.get("pass", f"`{c['path']}` looks right."))


@register("console")
async def check_console(c: dict, g: Grade) -> dict:
    history = g.lab.workspaces.history(g.ws)
    since = g.lab.workspaces.state(g.ws).get("set_up_at", 0)
    history = [h for h in history if h.get("t", 0) >= since]
    rx = re.compile(c["regex"])
    tried = [h for h in history if rx.search(h.get("line", ""))]
    if "exit" in c:  # a specific exit code, e.g. 2 from plan -detailed-exitcode
        hits = [h for h in tried if h.get("code") == c["exit"]]
    else:
        hits = [h for h in tried if not c.get("succeeded", True) or h.get("code") == 0]
    ok, need = _count_ok(len(hits), c.get("count"))
    if not ok:
        if tried and not hits and "exit" in c:
            last = tried[-1]
            return result(c, FAIL, c.get("hint", f"`{last['line']}` exited {last.get('code')}, not {c['exit']}."))
        if tried and not hits:
            last = tried[-1]
            return result(c, FAIL, f"You ran `{last['line']}` but it failed: {first_error(last.get('output', '')) if last.get('output') else 'exit ' + str(last.get('code'))}")
        return result(c, FAIL, c.get("hint", f"Expected {need} command(s) matching `{c['regex']}` in the console."))
    if "before" in c:
        first = hits[0]
        before = re.compile(c["before"])
        earlier = [h for h in history if before.search(h.get("line", "")) and h["t"] < first["t"]]
        if not earlier:
            return result(c, FAIL, c.get("hint_order", f"Look first: run something matching `{c['before']}` before `{first['line']}`."))
    if c.get("not_before"):
        first = hits[0]
        bad = re.compile(c["not_before"])
        earlier = [h for h in history if bad.search(h.get("line", "")) and h["t"] < first["t"]]
        if earlier:
            return result(c, FAIL, c.get("hint_order", f"You ran `{earlier[0]['line']}` before `{first['line']}`."))
    if c.get("output_regex") and not any(re.search(c["output_regex"], h.get("output", ""), re.M) for h in hits):
        return result(c, FAIL, c.get("hint", "The command ran, but its output doesn't show what this goal is after."))
    return result(c, PASS, c.get("pass", f"Ran `{hits[-1]['line']}`."))


@register("exit")
async def check_exit(c: dict, g: Grade) -> dict:
    job = g.lab.jobs.last_run(g.ws, g.lesson.id)
    if job is None:
        return result(c, FAIL, "Press Run first.")
    want = c.get("code", 0)
    if job.exit_code is None:
        return result(c, PENDING, "Still running.")
    if job.exit_code == want:
        return result(c, PASS, c.get("pass", "The run finished cleanly." if want == 0 else f"The run exited {want}, as expected."))
    text = "\n".join(l["text"] for l in job.output if l["stream"] in ("stderr", "stdout"))
    return result(c, FAIL, hint(c, f"The run exited {job.exit_code}: {first_error(text)}"))


@register("output")
async def check_output(c: dict, g: Grade) -> dict:
    job = g.lab.jobs.last_run(g.ws, g.lesson.id)
    if job is None:
        return result(c, FAIL, "Press Run first.")
    text = "\n".join(l["text"] for l in job.output if l["stream"] in ("stdout", "stderr"))
    if c.get("regex") and not re.search(c["regex"], text, re.M):
        return result(c, FAIL, hint(c, c.get("fail", "The run's output doesn't show what this goal is after.")))
    if c.get("not_regex") and re.search(c["not_regex"], text, re.M):
        return result(c, FAIL, hint(c, c.get("fail", f"The run printed `{re.search(c['not_regex'], text, re.M).group(0)[:120]}`.")))
    return result(c, PASS, c.get("pass", "The run's output looks right."))
