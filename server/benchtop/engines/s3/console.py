"""A read-only S3 console for incidents: ``aws s3api``-style commands run as the auditor.

The auditor may read the scenario's buckets and their configuration, nothing
more, so the console can't fix an incident by accident: the learner diagnoses
here and answers the questions; the platform's reset repairs the scenario.
"""

from __future__ import annotations

import datetime
import json
import shlex
from typing import Any

from botocore.exceptions import ClientError

from .admin import usage_of
from .runs import blocking, client

COMMANDS = {
    "list-objects-v2": ("list_objects_v2", {"bucket": "Bucket", "prefix": "Prefix", "delimiter": "Delimiter", "max-keys": "MaxKeys", "start-after": "StartAfter"}),
    "list-object-versions": ("list_object_versions", {"bucket": "Bucket", "prefix": "Prefix", "max-keys": "MaxKeys"}),
    "list-multipart-uploads": ("list_multipart_uploads", {"bucket": "Bucket", "prefix": "Prefix"}),
    "head-object": ("head_object", {"bucket": "Bucket", "key": "Key", "version-id": "VersionId"}),
    "get-object-tagging": ("get_object_tagging", {"bucket": "Bucket", "key": "Key"}),
    "get-bucket-lifecycle-configuration": ("get_bucket_lifecycle_configuration", {"bucket": "Bucket"}),
    "get-bucket-policy": ("get_bucket_policy", {"bucket": "Bucket"}),
    "get-bucket-versioning": ("get_bucket_versioning", {"bucket": "Bucket"}),
    "get-bucket-cors": ("get_bucket_cors", {"bucket": "Bucket"}),
    "get-bucket-notification-configuration": ("get_bucket_notification_configuration", {"bucket": "Bucket"}),
    "list-buckets": ("list_buckets", {}),
}
INTS = {"MaxKeys"}
HELP = """Read-only S3 console (you are the auditor). Commands, with or without "aws s3api":
  list-buckets
  list-objects-v2 --bucket B [--prefix P] [--delimiter /] [--max-keys N] [--start-after K]
  list-object-versions --bucket B [--prefix P] [--max-keys N]
  list-multipart-uploads --bucket B [--prefix P]
  head-object --bucket B --key K [--version-id V]
  get-object-tagging --bucket B --key K
  get-bucket-lifecycle-configuration --bucket B
  get-bucket-policy --bucket B
  get-bucket-versioning --bucket B
  get-bucket-cors --bucket B
  get-bucket-notification-configuration --bucket B
  bucket-stats --bucket B        (the store's own counters: objects, bytes, open-upload parts)
Long listings are cut to 40 entries; use --prefix and --max-keys."""


def _json(v: Any) -> Any:
    if isinstance(v, (datetime.datetime, datetime.date)):
        return v.isoformat()
    if isinstance(v, bytes):
        return v.decode(errors="replace")
    return str(v)


def _trim(out: dict) -> dict:
    out.pop("ResponseMetadata", None)
    for k in ("Contents", "Versions", "DeleteMarkers", "Uploads", "CommonPrefixes"):
        if isinstance(out.get(k), list) and len(out[k]) > 40:
            out[f"{k}(shown)"] = f"40 of {len(out[k])}"
            out[k] = out[k][:40]
    if "Policy" in out and isinstance(out["Policy"], str):
        try:
            out["Policy"] = json.loads(out["Policy"])
        except ValueError:
            pass
    return out


async def run_line(line: str, endpoint: str, ak: str, sk: str, admin) -> dict:
    try:
        words = shlex.split(line)
    except ValueError as e:
        return {"ok": False, "output": f"Could not parse: {e}"}
    if words[:2] == ["aws", "s3api"]:
        words = words[2:]
    if not words or words[0] in ("help", "-h", "--help"):
        return {"ok": True, "output": HELP}
    cmd, rest = words[0], words[1:]
    args: dict[str, str] = {}
    i = 0
    while i < len(rest):
        w = rest[i]
        if not w.startswith("--"):
            return {"ok": False, "output": f"Unexpected `{w}`. Options look like --bucket NAME."}
        if i + 1 >= len(rest):
            return {"ok": False, "output": f"{w} needs a value."}
        args[w[2:]] = rest[i + 1]
        i += 2
    if cmd == "bucket-stats":
        if "bucket" not in args:
            return {"ok": False, "output": "bucket-stats needs --bucket."}
        try:
            stats = await admin.bucket_stats(args["bucket"])
        except Exception as e:
            return {"ok": False, "output": f"Could not read stats: {e}"}
        u = usage_of(stats)
        return {"ok": True, "output": json.dumps({"bucket": args["bucket"], "objects (incl. versions)": u["num_objects"], "bytes": u["size"],
                                                   "parts of unfinished uploads (rgw.multimeta)": u["multimeta_objects"], "index shards": u["num_shards"]}, indent=2)}
    if cmd not in COMMANDS:
        if cmd.startswith(("put-", "delete-", "create-", "copy-", "upload-", "abort-", "complete-", "restore-")):
            return {"ok": False, "output": f"{cmd}: the console is read-only. Answer the questions; the scenario is repaired when the drill ends."}
        return {"ok": False, "output": f"Unknown command {cmd}. Type help."}
    method, opts = COMMANDS[cmd]
    kw: dict[str, Any] = {}
    for k, v in args.items():
        if k not in opts:
            return {"ok": False, "output": f"{cmd} has no option --{k}. Options: {', '.join('--' + o for o in opts) or 'none'}."}
        kw[opts[k]] = int(v) if opts[k] in INTS else v
    s3 = client(endpoint, ak, sk, retries=1)
    try:
        out = await blocking(getattr(s3, method), **kw)
    except ClientError as e:
        err = e.response.get("Error", {})
        return {"ok": False, "output": f"An error occurred ({err.get('Code')}) when calling the {method} operation: {err.get('Message') or ''}".strip()}
    return {"ok": True, "output": json.dumps(_trim(out), indent=2, default=_json)}
