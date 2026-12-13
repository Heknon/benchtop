"""Entry point: ``python -m benchtop [api|runner|controller|terraform-runner|redislab|validate]``.

* ``api``        the site and its API (default)
* ``runner``     the sandboxed code runner (no secrets, no cluster access)
* ``controller`` the RabbitMQ controller (Docker socket or Kubernetes API)
* ``kafka-controller`` the Kafka course's broker controller (kill and start brokers)
* ``terraform-runner`` runs learners' terraform and oc commands in their workspaces
* ``redislab``   the Redis course's lab: sandboxes of real redis-server processes per run
* ``validate``   load every served course (``validate [folder ...]`` for other
                 folders) and exit non-zero if a course, a lesson pack
                 or a ``paths.yaml`` is broken. Run in CI and in the image build.
"""

from __future__ import annotations

import json
import logging
import os
import sys

from .config import env


def validate(argv: list[str]) -> int:
    from .catalog import Catalog
    from .config import Settings

    settings = Settings()
    roots = settings.courses_dirs
    as_json = "--json" in argv
    args = [a for a in argv if not a.startswith("--")]
    if args:  # one or more course folders: validate [folder ...]
        from pathlib import Path

        roots = [Path(a) for a in args]
    logging.getLogger("benchtop").setLevel(logging.CRITICAL)
    # Validate what this deployment serves: BENCHTOP_COURSES and BENCHTOP_COURSES_DISABLED apply.
    cat = Catalog.load(roots, settings.courses or None, settings.courses_disabled)
    report = []
    for c in cat.ordered():
        report.append({
            "id": c.id, "status": c.status, "engine": c.engine, "packs": len(c.registry.packs), "lessons": len(c.lessons()), "hours": c.summary()["hours"],
            "paths": [{"id": p.id, "hours": p.summary_public(c.registry)["hours"], "lessons": len(p.lessons)} for p in c.paths],
        })
    if as_json:
        print(json.dumps({"courses": report, "errors": cat.errors}, indent=2))
    else:
        for r in report:
            print(f"{r['id']:<16} {r['status']:<8} {r['engine']:<9} {r['packs']:>2} packs {r['lessons']:>4} lessons {r['hours']:>5}h")
            for p in r["paths"]:
                print(f"    path {p['id']:<28} {p['lessons']:>3} lessons {p['hours']:>5}h")
        if cat.errors:
            print(f"\n{len(cat.errors)} error(s):", file=sys.stderr)
            for e in cat.errors:
                print(f"  - {e}", file=sys.stderr)
        elif not cat.courses:
            print("no courses to serve: check BENCHTOP_COURSES_DIR, BENCHTOP_COURSES and BENCHTOP_COURSES_DISABLED", file=sys.stderr)
        else:
            print("\nall courses valid")
    return 1 if cat.errors or not cat.courses else 0


def main() -> None:
    role = (sys.argv[1] if len(sys.argv) > 1 else env("BENCHTOP_ROLE", "api")).lower()
    logging.basicConfig(level=env("BENCHTOP_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "pika", "kubernetes", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    host = env("BENCHTOP_HOST", "0.0.0.0")
    if role == "validate":
        sys.exit(validate(sys.argv[2:]))
    import uvicorn

    if role == "api":
        from .api import create_app
        from .config import Settings

        settings = Settings()
        uvicorn.run(create_app(settings), host=host, port=settings.port, log_level="warning", proxy_headers=True, forwarded_allow_ips="*")
    elif role == "runner":
        from .runner import create_runner_app

        uvicorn.run(create_runner_app(), host=host, port=int(os.getenv("BENCHTOP_PORT", "8001")), log_level="warning")
    elif role == "kafka-controller":
        from .engines.kafka.controller import create_controller_app

        uvicorn.run(create_controller_app(), host=host, port=int(os.getenv("BENCHTOP_PORT", "8003")), log_level="warning")
    elif role == "controller":
        from .engines.rabbitmq.controller import create_controller_app

        uvicorn.run(create_controller_app(), host=host, port=int(os.getenv("BENCHTOP_PORT", "8002")), log_level="warning")
    elif role == "terraform-runner":
        from .engines.terraform.runner import create_runner_app as create_terraform_runner

        uvicorn.run(create_terraform_runner(), host=host, port=int(os.getenv("BENCHTOP_PORT", "8003")), log_level="warning")
    elif role == "redislab":
        from .engines.redis.lab import create_lab_app

        uvicorn.run(create_lab_app(), host=host, port=int(os.getenv("BENCHTOP_PORT", "8090")), log_level="warning")
    else:
        sys.exit(f"unknown role {role!r}; expected api, runner, controller, kafka-controller, terraform-runner, redislab or validate")


if __name__ == "__main__":
    main()
