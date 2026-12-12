"""The lab's view of the OpenShift (MicroShift) cluster.

Everything goes through the `oc` client with the admin kubeconfig: object reads for
checks, workspace ServiceAccounts and their tokens, namespace cleanup, lesson setup steps
and faults. HTTP to the router goes straight to it with a `Host` header.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import time
from pathlib import Path
from typing import Any

import httpx

log = logging.getLogger("benchtop.terraform.cluster")

WS_NAMESPACE = "tf-lab-workspaces"
BOOTSTRAP = Path(__file__).resolve().parents[4] / "courses" / "terraform" / "deploy" / "cluster" / "bootstrap.yaml"  # overridden by the engine
PV_CLASS = "lab-local"           # static hostPath volumes made by deploy/microshift/prepare.sh
PV_ROOT = "/var/lib/tf-lab/pv"
SCRUB_IMAGE = "localhost/kestrel/web:1.0"


class ClusterError(RuntimeError):
    pass


class Cluster:
    def __init__(self, settings):
        self.settings = settings
        self._token_cache: dict[str, tuple[str, float]] = {}

    # ------------------------------------------------------------- plumbing

    def _env(self) -> dict[str, str]:
        path = ":".join(p for p in [self.settings.tool_path, os.environ.get("PATH", "/usr/bin:/bin")] if p)
        return {"PATH": path, "HOME": os.environ.get("HOME", "/tmp"), "KUBECONFIG": self.settings.admin_kubeconfig, "LANG": "C.UTF-8"}

    async def oc(self, *args: str, stdin: str | None = None, timeout: float = 30, check: bool = True) -> tuple[int, str, str]:
        proc = await asyncio.create_subprocess_exec(
            "oc", *args, env=self._env(), stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(stdin.encode() if stdin is not None else None), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise ClusterError(f"oc {' '.join(args[:3])} timed out after {timeout:g}s")
        code = proc.returncode or 0
        if check and code != 0:
            raise ClusterError(err.decode(errors="replace").strip() or f"oc {' '.join(args[:3])} exited {code}")
        return code, out.decode(errors="replace"), err.decode(errors="replace")

    async def shell(self, command: str, timeout: float = 60) -> tuple[int, str]:
        """Run a shell command as the lab (admin kubeconfig). Used by lesson `setup.lab` steps and faults."""
        proc = await asyncio.create_subprocess_exec(
            "bash", "-c", command, env=self._env(), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return -9, f"timed out after {timeout:g}s"
        return proc.returncode or 0, out.decode(errors="replace")

    # ------------------------------------------------------------- reads

    async def get(self, kind: str, name: str, namespace: str | None = None) -> dict | None:
        args = ["get", kind, name, "-o", "json", "--ignore-not-found"]
        if namespace:
            args += ["-n", namespace]
        _, out, _ = await self.oc(*args, timeout=15)
        return json.loads(out) if out.strip() else None

    async def list(self, kind: str, namespace: str | None = None, selector: str | None = None, all_namespaces: bool = False) -> list[dict]:
        args = ["get", kind, "-o", "json"]
        if all_namespaces:
            args.append("-A")
        elif namespace:
            args += ["-n", namespace]
        if selector:
            args += ["-l", selector]
        code, out, err = await self.oc(*args, timeout=20, check=False)
        if code != 0:
            if "NotFound" in err or "doesn't have a resource type" in err:
                return []
            raise ClusterError(err.strip())
        return json.loads(out).get("items", [])

    async def namespaces(self, prefix: str) -> list[dict]:
        """Namespaces named <prefix>*, plus those a lesson's setup labelled
        tf-lab/ws=<ws> (namespaces outside the workspace's own prefix, such as
        team-<ws>, that it must not write to but the lab must still clean up)."""
        ws = prefix.rstrip("-")
        return [n for n in await self.list("namespaces")
                if n["metadata"]["name"].startswith(prefix)
                or (n["metadata"].get("labels") or {}).get("tf-lab/ws") == ws]

    async def events(self, namespace: str, limit: int = 20) -> list[dict]:
        items = await self.list("events", namespace)
        items.sort(key=lambda e: e.get("lastTimestamp") or e.get("eventTime") or e["metadata"].get("creationTimestamp") or "")
        return [{
            "type": e.get("type"), "reason": e.get("reason"), "message": e.get("message"),
            "object": f"{e.get('involvedObject', {}).get('kind')}/{e.get('involvedObject', {}).get('name')}",
            "time": e.get("lastTimestamp") or e.get("eventTime"), "count": e.get("count", 1),
        } for e in items[-limit:]]

    async def version(self) -> dict:
        _, out, _ = await self.oc("version", "-o", "json", timeout=10)
        return json.loads(out)

    async def healthy(self) -> tuple[bool, str]:
        try:
            code, out, err = await self.oc("get", "--raw", "/readyz", timeout=5, check=False)
            return code == 0 and out.strip() == "ok", (out.strip() or err.strip())[:200]
        except Exception as e:  # oc missing, no kubeconfig
            return False, str(e)[:200]

    # ------------------------------------------------------------- writes

    async def apply(self, manifest: str, namespace: str | None = None, server_side: bool = False) -> str:
        args = ["apply", "-f", "-"]
        if namespace:
            args += ["-n", namespace]
        if server_side:
            args += ["--server-side", "--force-conflicts", "--field-manager", "tf-lab"]
        _, out, _ = await self.oc(*args, stdin=manifest, timeout=60)
        return out

    async def bootstrap(self) -> None:
        await self.apply(Path(getattr(self, "bootstrap_file", BOOTSTRAP)).read_text())

    async def delete_namespaces(self, prefix: str, wait_s: float = 90) -> list[str]:
        """Delete every namespace named <prefix>* and wait until they are gone."""
        names = [n["metadata"]["name"] for n in await self.namespaces(prefix)]
        if not names:
            return []
        await self.oc("delete", "namespace", *names, "--wait=false", "--ignore-not-found", timeout=30)
        started = time.time()
        forced = False
        while time.time() < started + wait_s:
            left = [n["metadata"]["name"] for n in await self.namespaces(prefix)]
            if not left:
                break
            if not forced and time.time() > started + 20:
                # Pods whose containers are already gone (a node restart, a hung pull) can
                # sit in Terminating forever; the namespace waits for them.
                forced = True
                for ns in left:
                    await self.oc("delete", "pods", "--all", "-n", ns, "--force", "--grace-period=0", check=False, timeout=30)
            await asyncio.sleep(1)
        return names

    async def delete_cluster_scoped(self, ws: str) -> None:
        """CRDs a workspace created (their names contain the workspace id), and
        cluster-scoped objects a lesson's setup labelled tf-lab/ws=<ws>."""
        for crd in await self.list("customresourcedefinitions"):
            name = crd["metadata"]["name"]
            if f".{ws}." in name:
                await self.oc("delete", "crd", name, "--ignore-not-found", "--wait=false", check=False)
        await self.oc("delete", "clusterrolebindings", "-l", f"tf-lab/ws={ws}", "--ignore-not-found", check=False)

    async def recycle_volumes(self, wait_s: float = 90) -> list[str]:
        """Make Released lab volumes Available again: empty their directories with a
        short-lived root pod in tf-lab-system, then clear the old claim reference.
        The volumes use the Retain policy, so without this every PVC a lesson
        deletes would use up one volume for good."""
        released = [
            p for p in await self.list("persistentvolumes")
            if p.get("spec", {}).get("storageClassName") == PV_CLASS
            and p.get("status", {}).get("phase") == "Released"
            and p["spec"].get("hostPath", {}).get("path", "").startswith(PV_ROOT + "/")
        ]
        if not released:
            return []
        subdirs = [p["spec"]["hostPath"]["path"][len(PV_ROOT) + 1:] for p in released]
        if any(not d or "/" in d or d.startswith(".") for d in subdirs):
            log.warning("recycle: unexpected volume paths %s", subdirs)
            return []
        name = f"scrub-{int(time.time())}"
        script = " && ".join(f"find /pv/{d} -mindepth 1 -delete" for d in subdirs)
        pod = {
            "apiVersion": "v1", "kind": "Pod",
            "metadata": {"name": name, "namespace": "tf-lab-system", "labels": {"app": "tf-lab-scrub"}},
            "spec": {
                "restartPolicy": "Never",
                "securityContext": {"runAsUser": 0, "seccompProfile": {"type": "RuntimeDefault"}},
                "containers": [{
                    "name": "scrub", "image": SCRUB_IMAGE, "command": ["sh", "-c", script],
                    "securityContext": {"allowPrivilegeEscalation": False, "capabilities": {"drop": ["ALL"], "add": ["DAC_OVERRIDE", "FOWNER"]}},
                    "volumeMounts": [{"name": "pv", "mountPath": "/pv"}],
                }],
                "volumes": [{"name": "pv", "hostPath": {"path": PV_ROOT, "type": "Directory"}}],
            },
        }
        await self.apply(json.dumps(pod))
        phase, started = "", time.time()
        while time.time() < started + wait_s:
            got = await self.get("pod", name, "tf-lab-system") or {}
            phase = got.get("status", {}).get("phase", "")
            if phase in ("Succeeded", "Failed"):
                break
            await asyncio.sleep(1)
        await self.oc("delete", "pod", name, "-n", "tf-lab-system", "--ignore-not-found", "--wait=false", check=False)
        if phase != "Succeeded":
            log.warning("recycle: scrub pod ended %s", phase or "timed out")
            return []
        names = [p["metadata"]["name"] for p in released]
        for n in names:
            await self.oc("patch", "pv", n, "--type", "json", "-p", '[{"op":"remove","path":"/spec/claimRef"}]', check=False)
        return names

    # ------------------------------------------------------------- workspaces

    async def ensure_workspace_sa(self, ws: str) -> None:
        await self.apply(json.dumps({"apiVersion": "v1", "kind": "ServiceAccount", "metadata": {"name": f"ws-{ws}", "namespace": WS_NAMESPACE}}))

    async def token(self, sa: str, namespace: str = WS_NAMESPACE, hours: int = 24) -> str:
        key = f"{namespace}/{sa}"
        cached = self._token_cache.get(key)
        if cached and cached[1] > time.time() + 3600:
            return cached[0]
        _, out, _ = await self.oc("create", "token", sa, "-n", namespace, f"--duration={hours}h", timeout=15)
        tok = out.strip()
        self._token_cache[key] = (tok, time.time() + hours * 3600)
        return tok

    async def ca_data(self) -> str | None:
        """The API server CA from the admin kubeconfig, for workspace kubeconfigs."""
        try:
            _, out, _ = await self.oc("config", "view", "--raw", "--minify", "-o", "json", timeout=10)
            cluster = json.loads(out)["clusters"][0]["cluster"]
            if cluster.get("certificate-authority-data"):
                return cluster["certificate-authority-data"]
            if cluster.get("certificate-authority"):
                return base64.b64encode(Path(cluster["certificate-authority"]).read_bytes()).decode()
        except Exception:
            log.exception("could not read the cluster CA")
        return None

    async def kubeconfig(self, sa: str, namespace: str = WS_NAMESPACE, context_ns: str = "default") -> str:
        token = await self.token(sa, namespace)
        ca = await self.ca_data()
        cluster: dict[str, Any] = {"server": self.settings.api_server}
        if ca:
            cluster["certificate-authority-data"] = ca
            # The API certificate names localhost, microshift and api.lab; a different
            # host (a docker bridge address) still verifies against the CA by name.
            host = self.settings.api_server.split("://", 1)[-1].split(":", 1)[0]
            name = getattr(self.settings, "tls_server_name", "microshift")
            if name and host not in ("localhost", name, "api.lab") and not host.endswith(".lab"):
                cluster["tls-server-name"] = name
        else:
            raise ClusterError("no certificate authority in the admin kubeconfig; workspace kubeconfigs need one")
        return json.dumps({
            "apiVersion": "v1", "kind": "Config", "current-context": "lab",
            "clusters": [{"name": "lab", "cluster": cluster}],
            "users": [{"name": sa, "user": {"token": token}}],
            "contexts": [{"name": "lab", "context": {"cluster": "lab", "user": sa, "namespace": context_ns}}],
        }, indent=2)

    # ------------------------------------------------------------- router

    async def http(self, host: str, path: str = "/", scheme: str = "http", timeout: float = 5) -> dict:
        """A request through the router for `host`. HTTPS is verified against the cluster's ingress CA."""
        base = self.settings.router_url.rstrip("/")
        started = time.monotonic()
        if scheme == "https":
            return await self._https(host, path, timeout, started)
        try:
            async with httpx.AsyncClient(timeout=timeout, trust_env=False) as c:
                r = await c.get(base + path, headers={"Host": host})
                return {"status": r.status_code, "body": r.text[:4000], "ms": round((time.monotonic() - started) * 1000), "error": None}
        except httpx.HTTPError as e:
            return {"status": 0, "body": "", "ms": round((time.monotonic() - started) * 1000), "error": type(e).__name__}

    async def ingress_ca(self) -> Path:
        """The CA that signs the router's default certificate (second cert in its chain)."""
        target = Path(os.environ.get("TMPDIR", "/tmp")) / "tf-lab-ingress-ca.pem"
        if target.exists() and time.time() - target.stat().st_mtime < 3600:
            return target
        sec = await self.get("secret", "router-certs-default", "openshift-ingress")
        if not sec:
            raise ClusterError("no router certificate secret in openshift-ingress")
        chain = base64.b64decode(sec["data"]["tls.crt"]).decode()
        certs = [c + "-----END CERTIFICATE-----\n" for c in chain.split("-----END CERTIFICATE-----") if "BEGIN" in c]
        target.write_text("".join(certs[1:] or certs))
        return target

    async def _https(self, host: str, path: str, timeout: float, started: float) -> dict:
        import socket
        from urllib.parse import urlparse

        router = urlparse(self.settings.router_url).hostname or "localhost"
        try:
            ip = socket.gethostbyname(router)
            ca = await self.ingress_ca()
        except (OSError, ClusterError) as e:
            return {"status": 0, "body": "", "ms": 0, "error": str(e)[:200]}
        proc = await asyncio.create_subprocess_exec(
            "curl", "-sS", "--noproxy", "*", "--max-time", str(timeout), "--resolve", f"{host}:443:{ip}", "--cacert", str(ca),
            "-o", "-", "-w", "\n%{http_code}", f"https://{host}{path}",
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        out, err = await proc.communicate()
        ms = round((time.monotonic() - started) * 1000)
        if proc.returncode != 0:
            return {"status": 0, "body": "", "ms": ms, "error": err.decode(errors="replace").strip()[:200]}
        body, _, code = out.decode(errors="replace").rpartition("\n")
        return {"status": int(code or 0), "body": body[:4000], "ms": ms, "error": None}
