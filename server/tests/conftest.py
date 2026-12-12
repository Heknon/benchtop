import os
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "server"))


@pytest.fixture
def make_client(monkeypatch):
    """Build a TestClient over the real courses with the given environment."""
    from fastapi.testclient import TestClient

    clients = []

    def make(**env):
        for k in list(os.environ):
            if k.startswith("BENCHTOP_"):
                monkeypatch.delenv(k, raising=False)
        monkeypatch.setenv("BENCHTOP_COURSES_DIR", str(ROOT / "courses"))
        monkeypatch.setenv("BENCHTOP_STATIC_DIR", str(ROOT / "nonexistent"))
        monkeypatch.setenv("BENCHTOP_ENVIRONMENT", "unit")
        monkeypatch.setenv("BENCHTOP_AUTH", "open")
        for k, v in env.items():
            monkeypatch.setenv(k, v)
        from benchtop.api import create_app
        from benchtop.config import Settings

        client = TestClient(create_app(Settings()))
        client.__enter__()
        clients.append(client)
        return client

    yield make
    for c in clients:
        c.__exit__(None, None, None)
