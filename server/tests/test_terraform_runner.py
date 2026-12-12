"""The runner's HTTP contract and workspace confinement."""
import os

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    (tmp_path / "lab9").mkdir()
    monkeypatch.setenv("BENCHTOP_TERRAFORM_WORKSPACES", str(tmp_path))
    from benchtop.engines.terraform.runner import create_runner_app
    return TestClient(create_runner_app())


def events(r):
    import json
    return [json.loads(line) for line in r.text.splitlines() if line.strip()]


def test_exec_streams_output_and_exit(client):
    r = client.post("/exec", json={"ws": "lab9", "command": "echo hi; exit 3", "timeout": 5})
    assert r.status_code == 200
    ev = events(r)
    assert {"type": "output", "stream": "stdout"}.items() <= ev[1].items() and ev[1]["text"] == "hi"
    assert ev[-1]["type"] == "exit" and ev[-1]["code"] == 3


def test_exec_runs_in_the_workspace(client, tmp_path):
    r = client.post("/exec", json={"ws": "lab9", "command": "pwd", "timeout": 5})
    assert events(r)[1]["text"] == str(tmp_path / "lab9")


@pytest.mark.parametrize("ws,cwd", [("../etc", ""), ("lab9", "../.."), ("LAB 9", ""), ("lab9", "/etc")])
def test_exec_refuses_escapes(client, ws, cwd):
    r = client.post("/exec", json={"ws": ws, "cwd": cwd, "command": "true", "timeout": 5})
    assert r.status_code == 400


def test_exec_kills_on_timeout(client):
    r = client.post("/exec", json={"ws": "lab9", "command": "sleep 30", "timeout": 1})
    assert events(r)[-1]["code"] != 0
