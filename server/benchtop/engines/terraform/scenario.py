"""The kestrel scenario: a platform team's Terraform repository, its CI bot, live traffic, and
the faults incidents and the experiment inject.

Layout (``BENCHTOP_TERRAFORM_SCENARIO_DIR``, private to the lab: it applies with the admin kubeconfig, so it
never lives under the learners' workspaces):

    repo/                   the platform repository; the CI bot commits, plans and applies here
    console/                a clone learners investigate in, as the read-only `investigator`
    investigator.kubeconfig
    home/

The baseline comes from ``plugins/scenarios/kestrel/repo``; ``faults.yaml`` describes the
commits each fault makes. ``reset()`` restores the baseline repository and applies it to both
workspaces, the way CI would.
"""

from __future__ import annotations

import asyncio
import collections
import logging
import os
import re
import shlex
import shutil
import signal
import statistics
import time
from pathlib import Path
from typing import Any

import yaml

log = logging.getLogger("benchtop.terraform.scenario")

CI_AUTHOR = "kestrel-ci <ci@kestrel.internal>"
STATE_NS = "tf-state"
TARGETS = {"shop": "kestrel-shop", "payments": "kestrel-payments"}
OUTPUT_LIMIT = 20000

# The investigation console: what may run, and which arguments are refused.
CONSOLE_COMMANDS: dict[str, set[str] | None] = {
    "git": {"log", "show", "diff", "status", "blame", "grep", "ls-files", "shortlog", "rev-parse", "branch", "tag"},
    "terraform": {"plan", "show", "output", "version", "providers", "validate", "state", "workspace", "graph"},
    "oc": {"get", "describe", "logs", "events", "explain", "api-resources", "version", "whoami", "auth", "rollout"},
    "kubectl": {"get", "describe", "logs", "events", "explain", "api-resources", "version", "auth", "rollout"},
    "cat": None, "ls": None, "head": None, "tail": None, "grep": None, "jq": None, "wc": None,
    "sort": None, "uniq": None, "cut": None, "base64": None, "gunzip": None, "date": None, "echo": None,
}
SUBCOMMANDS = {
    ("terraform", "state"): {"list", "show", "pull"},
    ("terraform", "workspace"): {"list", "show", "select"},
    ("oc", "rollout"): {"history", "status"},
    ("kubectl", "rollout"): {"history", "status"},
    ("oc", "auth"): {"can-i", "whoami"},
    ("kubectl", "auth"): {"can-i", "whoami"},
}
_IDENTITY = r"kubeconfig|token|server|as|as-group|as-uid|certificate-authority|client-certificate|client-key|insecure-skip-tls-verify|cluster|user|context"
REFUSED_FLAGS = {
    "oc": re.compile(rf"^--?({_IDENTITY})\b"),
    "kubectl": re.compile(rf"^--?({_IDENTITY})\b"),
    # git can run programs through config, pagers and diff drivers, and write files with --output.
    "git": re.compile(r"^(-c|-O.*|--(output|exec|upload-pack|ext-diff|open-files-in-pager|textconv|no-index|config-env)\b.*)$"),
    "jq": re.compile(r"^--(rawfile|slurpfile)\b"),
    "terraform": re.compile(r"^-(chdir|state|state-out|backup)\b"),
}


class ConsoleRefused(ValueError):
    pass


def parse_console(line: str) -> list[list[str]]:
    """Split a console line into validated pipeline segments, or raise ConsoleRefused.

    Every token is re-quoted before the shell sees it, so `$(...)`, globs and variables are
    plain text; only `|` between commands is a pipe."""
    if not line.strip():
        raise ConsoleRefused("Type a command.")
    lex = shlex.shlex(line, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError as e:
        raise ConsoleRefused(f"Couldn't parse that: {e}.") from None
    segments: list[list[str]] = [[]]
    for t in tokens:
        if t == "|":
            segments.append([])
        elif t and set(t) <= set("();<>|&"):
            raise ConsoleRefused("Only single commands and pipes (`|`) are allowed: no `;`, `&&`, redirects or subshells.")
        else:
            segments[-1].append(t)
    for argv in segments:
        if not argv:
            raise ConsoleRefused("Empty command around `|`.")
        cmd = argv[0]
        if cmd not in CONSOLE_COMMANDS:
            raise ConsoleRefused(f"`{cmd}` isn't available here. Try git, terraform, oc, jq, grep, cat, head, tail, ls, wc.")
        allowed = CONSOLE_COMMANDS[cmd]
        if allowed is not None:
            words = [a for a in argv[1:] if not a.startswith("-")]
            sub = words[0] if words else ""
            if sub not in allowed:
                raise ConsoleRefused(f"`{cmd} {sub}` isn't allowed in the investigation console: it's read-only. "
                                     f"Allowed: {', '.join(sorted(allowed))}.")
            subsub = SUBCOMMANDS.get((cmd, sub))
            if subsub is not None and (len(words) < 2 or words[1] not in subsub):
                raise ConsoleRefused(f"`{cmd} {sub}` allows only: {', '.join(sorted(subsub))}.")
        refused = REFUSED_FLAGS.get(cmd)
        for a in argv[1:]:
            if a.startswith(("/", "~")) or ".." in a or "=/" in a or "=~" in a:
                raise ConsoleRefused(f"`{a}`: only paths inside the repository checkout.")
            if refused and refused.match(a):
                raise ConsoleRefused(f"`{a}` isn't allowed here.")
    return segments


class Scenario:
    def __init__(self, lab, path: Path):
        self.lab = lab
        self.path = path
        self.meta = yaml.safe_load((path / "scenario.yaml").read_text()) or {}
        self.faults: dict[str, dict] = yaml.safe_load((path / "faults.yaml").read_text()) or {}
        s = lab.settings
        self.root = Path(s.scenario_dir)
        self.repo = self.root / "repo"
        self.console_dir = self.root / "console"
        self.investigator = self.root / "investigator.kubeconfig"
        self.ready = False
        self.detail = "starting"
        self.lock = asyncio.Lock()
        self.run_no = 0
        self.runs: list[dict] = []
        self.loops: list[asyncio.Task] = []
        self.samples: dict[str, collections.deque] = {k: collections.deque(maxlen=900) for k in TARGETS}
        self.replicas: collections.deque = collections.deque(maxlen=900)
        # Namespaces a fault left in a state only recreation fixes. On boot nobody knows what
        # happened before the lab restarted, so payments (the one with data) starts fresh.
        self.dirty: set[str] = {"kestrel-payments"}
        self._traffic: asyncio.Task | None = None
        self.rps = 1.0

    # ------------------------------------------------------------------ public

    def public(self) -> dict:
        return {"id": self.meta.get("id", "kestrel"), "title": self.meta.get("title", "kestrel"),
                "description": self.meta.get("description", ""), "state": "ready" if self.ready else self.detail}

    def health(self) -> dict:
        return {"ok": self.ready, "detail": "ready" if self.ready else self.detail}

    def status(self) -> dict:
        last = {k: (list(v)[-1] if v else None) for k, v in self.samples.items()}
        return {"ready": self.ready, "detail": self.detail, "runs": self.runs[-10:], "traffic": last}

    async def start(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        (self.root / "home").mkdir(exist_ok=True)
        self._traffic = asyncio.create_task(self._traffic_loop())
        asyncio.create_task(self._boot())

    async def _boot(self) -> None:
        try:
            await self.reset()
        except Exception as e:  # the lab still works without the scenario
            log.exception("scenario boot failed")
            self.detail = f"failed to start: {e}"

    # ------------------------------------------------------------------ processes

    def _env(self, admin: bool = True) -> dict[str, str]:
        s = self.lab.settings
        kube = s.admin_kubeconfig if admin else str(self.investigator)
        path = ":".join(p for p in [s.tool_path, "/usr/local/bin:/usr/bin:/bin"] if p)
        return {
            "PATH": path, "LANG": "C.UTF-8", "TERM": "dumb", "HOME": str(self.root / "home"),
            "KUBECONFIG": kube, "KUBE_CONFIG_PATH": kube,
            "TF_CLI_CONFIG_FILE": s.terraformrc, "TF_IN_AUTOMATION": "1", "TF_INPUT": "0", "CHECKPOINT_DISABLE": "1",
            "GIT_PAGER": "cat", "PAGER": "cat", "GIT_TERMINAL_PROMPT": "0",
        }

    async def sh(self, command: str, cwd: Path | None = None, *, admin: bool = True, timeout: float = 300,
                 env: dict[str, str] | None = None, on_start=None) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            "bash", "-c", command, cwd=str(cwd or self.repo), env=self._env(admin) | (env or {}),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, start_new_session=True)
        watcher = asyncio.create_task(on_start(proc)) if on_start else None
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            _killpg(proc)
            out = b"\n[timed out]"
            await proc.wait()
        finally:
            if watcher:
                watcher.cancel()
        return (proc.returncode if proc.returncode is not None else -1), out.decode(errors="replace")

    async def oc(self, *args: str, timeout: float = 60) -> tuple[int, str]:
        return await self.sh(shlex.join(["oc", *args]), cwd=self.root, timeout=timeout)

    # ------------------------------------------------------------------ git and CI

    async def git_commit(self, message: str, author: str, date: str | None = None) -> str:
        name, email = re.match(r"(.*) <(.*)>", author).groups()
        env = {"GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email, "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email}
        if date:
            env |= {"GIT_AUTHOR_DATE": date, "GIT_COMMITTER_DATE": date}
        await self.sh("git add -A", env=env)
        code, out = await self.sh(f"git commit -q -m {shlex.quote(message)} && git rev-parse --short HEAD", env=env)
        return out.strip().splitlines()[-1] if code == 0 else ""

    async def ci(self, title: str, *, workspace: str = "default", varfile: str | None = None, job: str = "apply",
                 kill_after_lock: bool = False) -> int:
        """Plan and apply as the CI bot, log to ci/runs/NNNN.log, commit the log."""
        self.run_no += 1
        n = self.run_no
        varfile = varfile or ("prod.tfvars" if workspace == "default" else f"{workspace}.tfvars")
        code, head = await self.sh("git rev-parse --short HEAD")
        head = head.strip()
        started = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        cmd = (f"terraform workspace select -or-create {shlex.quote(workspace)} >/dev/null && "
               f"terraform plan -input=false -no-color -out=ci.tfplan -var-file={shlex.quote(varfile)} && "
               f"terraform apply -input=false -no-color ci.tfplan")

        plan_file = self.repo / "ci.tfplan"
        plan_file.unlink(missing_ok=True)

        async def killer(proc):
            # A runner that vanishes mid-apply: SIGKILL the moment the apply holds the state lock.
            # The plan takes the lock too, and unlocking only clears the Lease's holderIdentity,
            # so watch for a holder appearing after the saved plan exists. A watch, not polling:
            # a one-resource apply holds the lock for about a second.
            lease = f"lock-tfstate-{workspace}-kestrel"
            w = await asyncio.create_subprocess_exec(
                "oc", "get", "lease", "-n", STATE_NS, "--watch", "--output-watch-events",
                "-o", "jsonpath={.object.metadata.name} {.object.spec.holderIdentity}{\"\\n\"}",
                env=self._env(True), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True)
            try:
                while line := await w.stdout.readline():
                    name, _, holder = line.decode().strip().partition(" ")
                    if name == lease and holder and plan_file.exists():
                        _killpg(proc)
                        return
            finally:
                _killpg(w)

        code, out = await self.sh(cmd, timeout=600, on_start=killer if kill_after_lock else None)
        if kill_after_lock and code in (-9, 137, -1):
            out += "\n[runner lost: the job was killed]"
        status = "success" if code == 0 else "failed"
        header = (f"# CI run {n:04d}\n# job:        {job}\n# title:      {title}\n# commit:     {head}\n"
                  f"# workspace:  {workspace}\n# var-file:   {varfile}\n# started:    {started}\n# result:     {status} (exit {code})\n\n")
        (self.repo / "ci" / "runs").mkdir(parents=True, exist_ok=True)
        (self.repo / "ci" / "runs" / f"{n:04d}.log").write_text(header + out)
        await self.git_commit(f"ci: run {n:04d} {job} {workspace} @ {head}: {status}", CI_AUTHOR)
        self.runs.append({"n": n, "title": title, "workspace": workspace, "status": status, "at": time.time()})
        await self._sync_console()
        return code

    async def _sync_console(self) -> None:
        if (self.console_dir / ".git").exists():
            await self.sh("git fetch -q origin && git reset -q --hard origin/HEAD", cwd=self.console_dir, admin=False, timeout=30)

    # ------------------------------------------------------------------ reset

    async def reset(self) -> None:
        for t in self.loops:
            t.cancel()
        self.loops.clear()
        async with self.lock:
            self.ready = False
            self.detail = "resetting"
            log.info("scenario: resetting")
            cluster = self.lab.cluster
            # Objects faults create outside Terraform, and stuck locks.
            await self.oc("delete", "hpa", "--all", "-n", "kestrel-shop", "--ignore-not-found")
            await self.oc("delete", "lease", "--all", "-n", STATE_NS, "--ignore-not-found")
            # Namespaces a fault changed in ways an apply can't undo (a new UID range).
            for ns in sorted(self.dirty):
                await self.oc("delete", "namespace", ns, "--ignore-not-found", "--wait=true", "--timeout=120s", timeout=150)
            self.dirty.clear()
            await self._wait_namespaces_settled()
            try:
                await cluster.recycle_volumes()
            except Exception as e:
                log.warning("scenario: volume recycle failed: %s", e)
            await self._baseline_repo()
            self.detail = "applying the baseline"
            ok = await self.ci("baseline", workspace="default") == 0
            ok = await self.ci("baseline", workspace="staging") == 0 and ok
            if not ok:
                # Start over from nothing: no namespaces, no state.
                log.warning("scenario: baseline apply failed; recreating from scratch")
                self.detail = "recreating from scratch"
                await self.sh("oc delete namespace -l kestrel.io/project --wait=true --timeout=180s", cwd=self.root, timeout=200)
                await self.oc("delete", "secret", "--all", "-n", STATE_NS, "--ignore-not-found")
                await self.oc("delete", "lease", "--all", "-n", STATE_NS, "--ignore-not-found")
                await cluster.recycle_volumes()
                await self.sh("rm -rf .terraform && terraform init -input=false -no-color", timeout=120)
                ok = await self.ci("baseline", workspace="default") == 0
                ok = await self.ci("baseline", workspace="staging") == 0 and ok
            await self._console_checkout()
            for v in self.samples.values():
                v.clear()
            self.replicas.clear()
            self.ready = ok
            self.detail = "ready" if ok else "the baseline apply failed; see ci/runs"
            log.info("scenario: %s", self.detail)

    async def _wait_namespaces_settled(self, wait_s: float = 120) -> None:
        started = time.time()
        while time.time() < started + wait_s:
            code, out = await self.oc("get", "ns", "-o", "jsonpath={range .items[?(@.status.phase==\"Terminating\")]}{.metadata.name} {end}")
            if code != 0 or "kestrel" not in out:
                return
            await asyncio.sleep(2)

    async def _baseline_repo(self) -> None:
        if self.repo.exists():
            # Keep the provider plugins and the initialized backend; replace everything else.
            for p in self.repo.iterdir():
                if p.name not in (".terraform", ".terraform.lock.hcl"):
                    shutil.rmtree(p) if p.is_dir() else p.unlink()
        else:
            self.repo.mkdir(parents=True)
        shutil.copytree(self.path / "repo", self.repo, dirs_exist_ok=True)
        (self.repo / ".gitignore").write_text(".terraform/\nci.tfplan\n*.tfstate*\n")
        await self.sh("git init -q -b main .")
        month_ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 30 * 86400))
        await self.git_commit("Initial import of kestrel-platform", "Priya Raman <priya@kestrel.internal>", month_ago)
        await self.sh("git tag baseline")
        if not (self.repo / ".terraform").exists():
            code, out = await self.sh("terraform init -input=false -no-color", timeout=180)
            if code != 0:
                raise RuntimeError(f"terraform init failed: {out[-400:]}")
        self.run_no = 0
        self.runs.clear()

    async def _console_checkout(self) -> None:
        if not self.investigator.exists() or time.time() - self.investigator.stat().st_mtime > 12 * 3600:
            text = await self.lab.cluster.kubeconfig("investigator", namespace="tf-lab-system", context_ns="kestrel-shop")
            self.investigator.write_text(text)
            self.investigator.chmod(0o600)
        if self.console_dir.exists():
            shutil.rmtree(self.console_dir)
        await self.sh(f"git clone -q {shlex.quote(str(self.repo))} {shlex.quote(str(self.console_dir))}", cwd=self.root, admin=False)
        code, out = await self.sh("terraform init -input=false -no-color", cwd=self.console_dir, admin=False, timeout=180)
        if code != 0:
            log.warning("scenario: console init failed: %s", out[-300:])

    # ------------------------------------------------------------------ faults (drills ApplyFn)

    async def apply(self, faults: dict[str, dict]) -> None:
        for name, params in (faults or {}).items():
            await self.fault(name, params or {})

    async def load(self, rps: float) -> None:
        self.rps = max(0.2, float(rps))

    async def fault(self, name: str, params: dict) -> None:
        log.info("scenario: fault %s %s", name, params)
        if name == "pod-restart:payments":
            await self.oc("delete", "pod", "-n", "kestrel-payments", "-l", "app=web", "--wait=false")
        elif name == "oc-create:hpa-shop":
            await self.oc("autoscale", "deployment/web", "-n", "kestrel-shop", "--min=2", f"--max={params.get('max', 6)}", "--cpu-percent=70")
            self.loops.append(asyncio.create_task(self._autoscaler(int(params.get("max", 6)), float(params.get("every_s", 15)))))
        elif name == "ci-apply:docs-only":
            self.loops.append(asyncio.create_task(self._docs_loop(float(params.get("every_s", 120)), params.get("author"))))
        elif name in self.faults:
            await self._edit_fault(name, self.faults[name], params)
        else:
            raise KeyError(f"unknown fault {name}")

    async def _edit_fault(self, name: str, spec: dict, params: dict) -> None:
        for path, text in (spec.get("write") or {}).items():
            (self.repo / path).write_text(text)
        for path, text in (spec.get("append") or {}).items():
            with (self.repo / path).open("a") as f:
                f.write(text)
        for r in spec.get("replace") or []:
            p = self.repo / r["file"]
            s = p.read_text()
            if r["old"] not in s:
                raise RuntimeError(f"fault {name}: `{r['old'][:40]}` not in {r['file']}")
            p.write_text(s.replace(r["old"], r["new"], 1))
        self.dirty.update(spec.get("dirty") or [])
        if spec.get("message"):
            await self.git_commit(spec["message"], spec.get("author", "Alex Kim <alex@kestrel.internal>"))
        ci = spec.get("ci")
        if ci is not None:
            ci = ci or {}
            await self.ci(spec.get("message", name).splitlines()[0], workspace=ci.get("workspace", "default"),
                          varfile=ci.get("varfile"), job=ci.get("job", "apply"), kill_after_lock=bool(ci.get("kill_after_lock")))

    async def _autoscaler(self, top: int, every: float) -> None:
        """What the HPA would do under load (the lab has no metrics server)."""
        while True:
            await self.oc("scale", "deployment/web", "-n", "kestrel-shop", f"--replicas={top}")
            await asyncio.sleep(every)

    async def _docs_loop(self, every: float, author: str | None) -> None:
        i = 0
        while True:
            await asyncio.sleep(every if i else 5)
            i += 1
            with (self.repo / "README.md").open("a") as f:
                f.write(f"\n<!-- docs: clarified section {i} -->\n")
            await self.git_commit(f"docs: clarify README ({i})", author or "Jo Weber <jo@kestrel.internal>")
            await self.ci(f"docs: clarify README ({i})")

    # ------------------------------------------------------------------ traffic and queries

    async def _traffic_loop(self) -> None:
        apps = self.lab.settings.apps_domain
        tick = 0
        while True:
            try:
                for key, ns in TARGETS.items():
                    r = await self.lab.cluster.http(f"web-{ns}.{apps}", "/", "https", timeout=3)
                    self.samples[key].append((time.time(), r.get("status") or 0, r.get("ms") or 0))
                if tick % 3 == 0:
                    code, out = await self.oc("get", "deployment", "web", "-n", "kestrel-shop", "-o", "jsonpath={.status.readyReplicas}", timeout=10)
                    self.replicas.append((time.time(), int(out.strip() or 0) if code == 0 and out.strip().isdigit() else 0))
            except Exception as e:  # keep sampling
                log.debug("traffic: %s", e)
            tick += 1
            await asyncio.sleep(1.0 / self.rps if self.rps > 1 else 1.0)

    async def query(self, backend: str, language: str, q: str) -> float | None:
        """`availability:shop[:window_s]`, `latency_ms:shop[:window_s]`, `replicas:shop`."""
        kind, _, rest = q.partition(":")
        target, _, window = rest.partition(":")
        since = time.time() - float(window or 10)
        if kind == "replicas":
            return float(self.replicas[-1][1]) if self.replicas else None
        rows = [r for r in self.samples.get(target or "shop", []) if r[0] >= since]
        if not rows:
            return None
        if kind == "availability":
            return sum(1 for r in rows if 200 <= r[1] < 400) / len(rows)
        if kind == "latency_ms":
            return float(statistics.median(r[2] for r in rows))
        return None

    # ------------------------------------------------------------------ console and evidence

    async def console(self, line: str) -> dict:
        try:
            segments = parse_console(line)
        except ConsoleRefused as e:
            return {"line": line, "code": 2, "output": str(e)}
        if not self.console_dir.exists():
            return {"line": line, "code": 1, "output": "The scenario is still being set up."}
        command = " | ".join(shlex.join(seg) for seg in segments)
        code, out = await self.sh(f"set -o pipefail; {command}", cwd=self.console_dir, admin=False, timeout=90)
        if len(out) > OUTPUT_LIMIT:
            out = out[:OUTPUT_LIMIT] + f"\n[... {len(out) - OUTPUT_LIMIT} more characters]"
        return {"line": line, "code": code, "output": out}

    async def evidence(self, q: dict, command: str) -> tuple[bool, str]:
        r = await self.console(command)
        if r["code"] != 0 and not q.get("allow_failure"):
            return False, f"That command failed (exit {r['code']}): {r['output'][-300:]}"
        rx = q.get("expect_regex")
        if rx and not re.search(rx, r["output"], re.M | re.S):
            return False, q.get("hint", "That output doesn't show it. What would convince a colleague?")
        return True, ""


def _killpg(proc) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass
