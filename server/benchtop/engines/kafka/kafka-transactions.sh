#!/bin/sh
# kafka-transactions.sh as this lab runs it. Every subcommand is the real tool, except
# `abort`: writing an abort marker needs the CLUSTER_ACTION permission, which no learner's
# user has (it would let one run end another's transactions). For `abort`, the lab runs the
# real command as admin, for a partition of your run's own topics only.
for a in "$@"; do
  if [ "$a" = abort ]; then
    exec python3 - "$@" <<'PY'
import json, os, sys, urllib.request
url = os.environ["KAFKALAB_SINK_URL"].replace("/api/kafka/sink/", "/api/kafka/txn-abort/")
req = urllib.request.Request(url, data=json.dumps({"argv": sys.argv[1:]}).encode(), headers={"content-type": "application/json"})
try:
    out = json.load(urllib.request.urlopen(req, timeout=60))
except Exception as e:
    print(f"Could not reach the lab to abort the transaction: {e}", file=sys.stderr)
    sys.exit(1)
if out.get("output"):
    print(out["output"], file=sys.stdout if out.get("ok") else sys.stderr)
sys.exit(0 if out.get("ok") else 1)
PY
  fi
done
exec "$KAFKA_HOME/bin/kafka-transactions.sh" "$@"
