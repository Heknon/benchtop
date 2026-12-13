"""Course engines: the part of a course that is specific to its technology.

The platform handles accounts, the catalog, paths, progress, quizzes, queries
and the shared scenario for every course. An engine adds what only its
technology needs: how a code run is prepared and graded (OTLP telemetry for
OpenTelemetry, a vhost and the broker's view for RabbitMQ), and any extra routes
(the telemetry tap, the RabbitMQ console and workspaces).

A course names its engine in ``course.yaml`` (``engine: rabbitmq``). A new
course whose lessons are reading, quizzes, queries and verifications needs no
engine of its own: ``static`` covers it. One that runs learner code against a
new system (Redis, S3, Kubernetes) adds a module here with an ``Engine``
subclass and registers it in ``ENGINES``.
"""

from __future__ import annotations

from .base import Engine


def engine_class(name: str) -> type[Engine]:
    if name == "otel":
        from .otel import OtelEngine

        return OtelEngine
    if name == "rabbitmq":
        from .rabbitmq import RabbitEngine

        return RabbitEngine
    if name == "terraform":
        from .terraform import TerraformEngine

        return TerraformEngine
    if name == "s3":
        from .s3 import S3Engine

        return S3Engine
    if name == "kafka":
        from .kafka import KafkaEngine

        return KafkaEngine
    if name == "redis":
        from .redis import RedisEngine

        return RedisEngine
    if name == "static":
        from .base import StaticEngine

        return StaticEngine
    raise ValueError(f"unknown engine {name!r} (known: otel, rabbitmq, terraform, s3, kafka, redis, static)")


ENGINES = ("otel", "rabbitmq", "s3", "kafka", "redis", "terraform", "static")
