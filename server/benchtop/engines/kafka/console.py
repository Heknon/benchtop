"""A read-only console of Kafka CLI commands for incidents and experiments.

Learners type real commands (``kafka-consumer-groups.sh --bootstrap-server kafka:9092
--describe --group payments``); the console checks the tool and its flags against an
allowlist, points ``--bootstrap-server`` at the lab, adds the admin's client config,
and runs the command with argv (never a shell) and a timeout. Anything that changes
the cluster (create, delete, alter, reset --execute, abort) is refused: incidents are
diagnosed here and fixed in code. ``curl`` may GET the Connect worker and the registry.
"""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import tempfile
from pathlib import Path

import httpx

TOOLS = {
    "kafka-topics.sh": {"--describe", "--list"},
    "kafka-consumer-groups.sh": {"--describe", "--list"},
    "kafka-get-offsets.sh": None,
    "kafka-transactions.sh": {"list", "describe", "describe-producers", "find-hanging"},
    "kafka-console-consumer.sh": None,
    "kafka-configs.sh": {"--describe"},
    "kafka-metadata-quorum.sh": {"describe"},
    "kafka-share-groups.sh": {"--describe", "--list"},
    "kafka-broker-api-versions.sh": None,
    "kafka-log-dirs.sh": {"--describe"},
}
FORBIDDEN = {"--delete", "--alter", "--create", "--execute", "--add-config", "--delete-config", "--reset-offsets", "--delete-offsets",
             "abort", "force-terminate", "--command-config", "--consumer.config", "--producer.config", "--consumer-property", "--config",
             "--add", "--remove", "--partitions", "--to-earliest", "--to-latest", "--to-offset", "--entity-default"}
MAX_OUT = 60_000
HELP = """Read-only commands against the lab cluster. --bootstrap-server and the client
config are added for you; anything that changes the cluster is refused.

  kafka-topics.sh --describe [--topic T]       partitions, leaders, ISR
  kafka-consumer-groups.sh --describe --group G   committed offsets, lag, members
  kafka-consumer-groups.sh --list
  kafka-get-offsets.sh --topic T [--time -1|-2]   end (-1) or start (-2) offsets
  kafka-console-consumer.sh --topic T --from-beginning [--partition P --offset O]
        [--property print.key=true --property print.headers=true]   (20 records at most)
  kafka-transactions.sh list | describe --transactional-id X | find-hanging --broker-id 1
  kafka-configs.sh --describe --entity-type topics|brokers|users --entity-name N
  kafka-metadata-quorum.sh describe --status
  kafka-log-dirs.sh --describe --topic-list T
  curl connect:8083/connectors/<name>/status     the Connect worker (GET only)
  curl registry:8081/subjects/<subject>/versions  the schema registry (GET only)
  clear                                          clear the screen"""


def _admin_props(s) -> str:
    fd, path = tempfile.mkstemp(prefix="benchtop-console-", suffix=".properties")
    with os.fdopen(fd, "w") as f:
        f.write("security.protocol=SASL_PLAINTEXT\nsasl.mechanism=SCRAM-SHA-512\n"
                f'sasl.jaas.config=org.apache.kafka.common.security.scram.ScramLoginModule required username="{s.admin_user}" password="{s.admin_password}";\n')
    return path


async def _curl(argv: list[str], s, http: httpx.AsyncClient) -> dict:
    urls = [a for a in argv[1:] if not a.startswith("-")]
    if not urls or any(a in ("-X", "--request", "-d", "--data", "-T") for a in argv):
        return {"ok": False, "output": "Only GET requests are allowed: curl connect:8083/connectors/<name>/config"}
    url = urls[0]
    url = re.sub(r"^(https?://)?connect(:8083)?", s.connect_url, url)
    url = re.sub(r"^(https?://)?registry(:8080|:8081)?(/apis/ccompat/v7)?", s.registry_url, url)
    if not (url.startswith(s.connect_url) or url.startswith(s.registry_url)):
        return {"ok": False, "output": "curl can reach the Connect worker (connect:8083) and the schema registry (registry:8081) only."}
    try:
        r = await http.get(url, timeout=10)
    except httpx.HTTPError as e:
        return {"ok": False, "output": f"curl: {type(e).__name__}"}
    return {"ok": r.status_code < 400, "output": r.text[:MAX_OUT]}


async def run_line(line: str, s, http: httpx.AsyncClient) -> dict:
    try:
        argv = shlex.split(line.strip())
    except ValueError as e:
        return {"ok": False, "output": f"Could not parse the command: {e}"}
    if not argv:
        return {"ok": False, "output": ""}
    if argv[0] == "help":
        return {"ok": True, "output": HELP}
    if any(t in ("|", ";", "&&", ">", "<", "`") for t in argv):
        return {"ok": False, "output": "Pipes and redirects are not available; run one command at a time."}
    tool = Path(argv[0]).name
    if tool == "curl":
        return await _curl(argv, s, http)
    if tool not in TOOLS:
        return {"ok": False, "output": f"Available: {', '.join(sorted(TOOLS))} and curl (GET)."}
    bad = [a for a in argv[1:] if a.split("=")[0] in FORBIDDEN]
    if bad:
        return {"ok": False, "output": f"{bad[0]} changes the cluster; this console is read-only."}
    actions = TOOLS[tool]
    if actions is not None and not any(a in actions for a in argv[1:]):
        return {"ok": False, "output": f"{tool} here supports: {', '.join(sorted(actions))}."}
    args = argv[1:]
    for flag in ("--bootstrap-server", "--bootstrap-controller"):
        if flag in args:
            i = args.index(flag)
            del args[i:i + 2]
    props = _admin_props(s)
    args = ["--bootstrap-server", s.bootstrap, "--command-config" if tool != "kafka-console-consumer.sh" else "--consumer.config", props] + args
    if tool == "kafka-console-consumer.sh":
        if "--max-messages" not in args:
            args += ["--max-messages", "20"]
        else:
            i = args.index("--max-messages")
            args[i + 1] = str(min(200, int(args[i + 1]) if args[i + 1].isdigit() else 20))
        if "--timeout-ms" not in args:
            args += ["--timeout-ms", "6000"]
        if "--group" in args:
            return {"ok": False, "output": "Reading with a group would commit offsets; use --partition and --offset (or --from-beginning) instead."}
    cmd = [str(Path(s.kafka_home) / "bin" / tool), *args]
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "KAFKA_HEAP_OPTS": "-Xmx256m", "JAVA_HOME": os.environ.get("JAVA_HOME", ""),
           "KAFKA_LOG4J_OPTS": f"-Dlog4j2.configurationFile={s.kafka_home}/config/tools-log4j2.yaml", # replace kafka-run-class.sh's G1 default, not add a second collector
           "KAFKA_JVM_PERFORMANCE_OPTS": "-server -XX:+UseSerialGC -XX:TieredStopAtLevel=1 -Djava.awt.headless=true"}
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env={k: v for k, v in env.items() if v})
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout=40)
        except asyncio.TimeoutError:
            proc.kill()
            return {"ok": False, "output": "The command took longer than 40 s and was stopped."}
    finally:
        os.unlink(props)
    text = out.decode(errors="replace")
    text = "\n".join(ln for ln in text.splitlines() if not ln.startswith(("Picked up ", "Processed a total")) or "Processed a total" in ln)
    return {"ok": proc.returncode == 0, "output": text[:MAX_OUT]}
