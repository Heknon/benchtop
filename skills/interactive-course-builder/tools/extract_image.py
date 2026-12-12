#!/usr/bin/env python3
"""Copy a folder out of a container image, straight from its registry, with no Docker daemon.

Used to build a course's `target/` (the installed product its citations point at) on a
machine that has registry access but no Docker: a build agent, a cloud session, an
air-gapped host that reaches an internal registry. Standard library only.

    python tools/extract_image.py rabbitmq:3.13.7-management /opt/rabbitmq courses/rabbitmq/target
    python tools/extract_image.py registry.internal/mirror/rabbitmq:3.13.7-management /opt/rabbitmq target
    python tools/extract_image.py ghcr.io/org/image:tag /usr/lib/app/manifests.d target/assets --platform linux/arm64

Images without a registry host come from Docker Hub (`library/` is added for official
images). Anonymous token auth is used (Docker Hub, ghcr.io, quay.io and most internal
registries that allow anonymous pulls); set REGISTRY_AUTH="user:password" otherwise.
Layers are applied in order, honouring whiteouts, and only files under the requested
path are written. HTTPS_PROXY and SSL_CERT_FILE are respected.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import shutil
import ssl
import sys
import tarfile
import urllib.error
import urllib.request
from pathlib import Path, PurePosixPath

ACCEPT = ", ".join([
    "application/vnd.oci.image.index.v1+json",
    "application/vnd.docker.distribution.manifest.list.v2+json",
    "application/vnd.oci.image.manifest.v1+json",
    "application/vnd.docker.distribution.manifest.v2+json",
])


def parse_ref(ref: str) -> tuple[str, str, str]:
    """registry, repository, tag-or-digest."""
    first, _, rest = ref.partition("/")
    if rest and ("." in first or ":" in first or first == "localhost"):
        registry, path = first, rest
    else:
        registry, path = "registry-1.docker.io", ref
        if "/" not in path:
            path = f"library/{path}"
    if "@" in path:
        repo, _, tag = path.partition("@")
    else:
        m = re.match(r"^(.*?)(?::([\w][\w.-]*))?$", path)
        repo, tag = m.group(1), m.group(2) or "latest"
    return registry, repo, tag


class Registry:
    def __init__(self, registry: str, repo: str):
        self.base = f"https://{registry}/v2/{repo}"
        self.repo = repo
        self.token = ""
        cafile = os.environ.get("SSL_CERT_FILE")
        self.ctx = ssl.create_default_context(cafile=cafile) if cafile else ssl.create_default_context()

    def _open(self, url: str, accept: str = ACCEPT):
        headers = {"Accept": accept, "User-Agent": "course-builder-extract/1"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        try:
            return urllib.request.urlopen(urllib.request.Request(url, headers=headers), context=self.ctx, timeout=120)
        except urllib.error.HTTPError as e:
            if e.code != 401 or self.token:
                raise
            self._login(e.headers.get("WWW-Authenticate", ""))
            return self._open(url, accept)

    def _login(self, challenge: str) -> None:
        params = dict(re.findall(r'(\w+)="([^"]*)"', challenge))
        if "realm" not in params:
            raise SystemExit(f"registry asked for auth without a Bearer realm: {challenge!r}")
        query = f"service={params.get('service', '')}&scope={params.get('scope', f'repository:{self.repo}:pull')}"
        headers = {"User-Agent": "course-builder-extract/1"}
        if os.environ.get("REGISTRY_AUTH"):
            headers["Authorization"] = "Basic " + base64.b64encode(os.environ["REGISTRY_AUTH"].encode()).decode()
        with urllib.request.urlopen(urllib.request.Request(f"{params['realm']}?{query}", headers=headers),
                                    context=self.ctx, timeout=60) as r:
            body = json.load(r)
        self.token = body.get("token") or body.get("access_token") or ""

    def manifest(self, ref: str, platform: str) -> dict:
        with self._open(f"{self.base}/manifests/{ref}") as r:
            doc = json.load(r)
        if "manifests" in doc:  # an index: pick the platform
            os_, _, arch = platform.partition("/")
            arch, _, variant = arch.partition("/")
            for m in doc["manifests"]:
                p = m.get("platform", {})
                if p.get("os") == os_ and p.get("architecture") == arch and (not variant or p.get("variant") == variant):
                    return self.manifest(m["digest"], platform)
            raise SystemExit(f"no {platform} image in {ref}; available: "
                             + ", ".join(f"{m['platform']['os']}/{m['platform']['architecture']}" for m in doc["manifests"] if "platform" in m))
        return doc

    def blob(self, digest: str):
        return self._open(f"{self.base}/blobs/{digest}", accept="*/*")


def apply_layer(fileobj, prefix: PurePosixPath, dest: Path) -> int:
    n = 0
    with tarfile.open(fileobj=fileobj, mode="r|*") as tar:
        for m in tar:
            name = PurePosixPath("/" + m.name.lstrip("./").lstrip("/"))
            if name != prefix and prefix not in name.parents:
                continue
            rel = name.relative_to(prefix)
            target = dest / rel
            base = rel.name
            if base.startswith(".wh."):  # whiteouts from a later layer delete earlier files
                if base == ".wh..wh..opq":
                    shutil.rmtree(target.parent, ignore_errors=True)
                    target.parent.mkdir(parents=True, exist_ok=True)
                else:
                    victim = target.parent / base[4:]
                    shutil.rmtree(victim, ignore_errors=True) if victim.is_dir() else victim.unlink(missing_ok=True)
                continue
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            elif m.issym():
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink() or target.exists():
                    target.unlink()
                target.symlink_to(m.linkname)
            elif m.islnk():
                src = dest / PurePosixPath("/" + m.linkname.lstrip("./").lstrip("/")).relative_to(prefix) \
                    if PurePosixPath("/" + m.linkname.lstrip("./").lstrip("/")).is_relative_to(prefix) else None
                if src and src.exists():
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(src, target)
            elif m.isfile():
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.is_symlink():
                    target.unlink()
                with tar.extractfile(m) as f, open(target, "wb") as out:
                    shutil.copyfileobj(f, out)
                os.chmod(target, (m.mode & 0o777) | 0o600)
                n += 1
    return n


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("image", help="image reference, e.g. rabbitmq:3.13.7-management or registry.internal/x/y:tag")
    ap.add_argument("path", help="absolute folder inside the image to copy, e.g. /opt/rabbitmq")
    ap.add_argument("dest", type=Path, help="destination folder (replaced)")
    ap.add_argument("--platform", default="linux/amd64")
    args = ap.parse_args()
    prefix = PurePosixPath(args.path)
    if not prefix.is_absolute():
        ap.error("path must be absolute inside the image")
    registry, repo, ref = parse_ref(args.image)
    reg = Registry(registry, repo)
    manifest = reg.manifest(ref, args.platform)
    if args.dest.exists():
        shutil.rmtree(args.dest)
    args.dest.mkdir(parents=True)
    files = 0
    for layer in manifest.get("layers", []):
        with reg.blob(layer["digest"]) as r:
            files += apply_layer(io.BufferedReader(r, buffer_size=1 << 20), prefix, args.dest)
    if not files:
        print(f"{args.image}: nothing under {args.path}", file=sys.stderr)
        return 1
    print(f"extracted {files} files from {args.image}:{args.path} into {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
