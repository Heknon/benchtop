"""RGW Admin Ops API, signed with SigV4 like any S3 request.

The engine provisions every run's identities here (users, an IAM account),
reads bucket stats (``rgw.main``, ``rgw.multimeta``, ``num_shards``) and
purges users with their data when a run expires. Every call is plain HTTP to
the gateway, so it works the same with Docker Compose and on OpenShift.
"""

from __future__ import annotations

import json
import urllib.parse
from typing import Any

import httpx
from botocore.auth import S3SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials


class AdminError(RuntimeError):
    def __init__(self, status: int, body: Any):
        super().__init__(f"RGW admin API answered {status}: {body}")
        self.status = status
        self.body = body


class RGWAdmin:
    def __init__(self, endpoint: str, access_key: str, secret_key: str, http: httpx.AsyncClient | None = None):
        self.endpoint = endpoint.rstrip("/")
        self.creds = Credentials(access_key, secret_key)
        self.http = http or httpx.AsyncClient(timeout=30)

    async def call(self, method: str, path: str, params: dict | None = None, ok: tuple[int, ...] = (200,)) -> Any:
        # Spaces must be %20, not "+": RGW's SigV4 canonical query string rejects "+".
        query = urllib.parse.urlencode({k: v for k, v in (params or {}).items() if v is not None}, quote_via=urllib.parse.quote)
        url = f"{self.endpoint}{path}" + (f"?{query}" if query else "")
        req = AWSRequest(method=method, url=url)
        S3SigV4Auth(self.creds, "s3", "us-east-1").add_auth(req)
        r = await self.http.request(method, url, headers=dict(req.headers))
        try:
            body: Any = r.json()
        except (ValueError, json.JSONDecodeError):
            body = r.text
        if r.status_code not in ok:
            raise AdminError(r.status_code, body)
        return body

    # ---- users
    async def create_user(self, uid: str, name: str, access_key: str, secret_key: str, account_id: str | None = None, account_root: bool = False) -> dict:
        params = {"uid": uid, "display-name": name, "access-key": access_key, "secret-key": secret_key}
        if account_id:
            params["account-id"] = account_id
        if account_root:
            params["account-root"] = "true"
        return await self.call("PUT", "/admin/user", params)

    async def delete_user(self, uid: str) -> None:
        await self.call("DELETE", "/admin/user", {"uid": uid, "purge-data": "true"}, ok=(200, 404))

    async def list_users(self) -> list[str]:
        out = await self.call("GET", "/admin/metadata/user")
        return list(out) if isinstance(out, list) else []

    async def user_info(self, uid: str) -> dict:
        return await self.call("GET", "/admin/user", {"uid": uid})

    # ---- accounts (Ceph Squid)
    async def create_account(self, name: str) -> dict:
        return await self.call("POST", "/admin/account", {"name": name})

    async def delete_account(self, account_id: str) -> None:
        await self.call("DELETE", "/admin/account", {"id": account_id}, ok=(200, 404, 409))

    # ---- buckets
    async def bucket_stats(self, bucket: str) -> dict:
        return await self.call("GET", "/admin/bucket", {"bucket": bucket, "stats": "true"})

    async def info(self) -> dict:
        return await self.call("GET", "/admin/info")


def usage_of(stats: dict) -> dict:
    """Flatten bucket stats into the numbers checks and metrics use."""
    u = stats.get("usage") or {}
    main = u.get("rgw.main") or {}
    multi = u.get("rgw.multimeta") or {}
    return {
        "num_objects": int(main.get("num_objects") or 0),
        "size": int(main.get("size") or 0),
        "size_actual": int(main.get("size_actual") or 0),
        "multimeta_objects": int(multi.get("num_objects") or 0),
        "multimeta_size": int(multi.get("size") or 0),
        "num_shards": int(stats.get("num_shards") or 0),
    }
