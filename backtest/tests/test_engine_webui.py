"""Backtest web UI (FastAPI) routes, with the registry in tmp and the job
subprocess faked so nothing actually runs."""

import json

import pytest
from fastapi.testclient import TestClient

from engine import registry, webui


@pytest.fixture
def client(tmp_path, monkeypatch):
    strat = tmp_path / "strategies"
    (strat / "sub").mkdir(parents=True)
    (strat / "a.yaml").write_text("name: a\nsignal: s.py::f\n")
    (strat / "sub" / "b.yaml").write_text("name: b\n")
    (tmp_path / "strategies_old").mkdir()
    (tmp_path / "strategies_old" / "x.yaml").write_text("secret: 1\n")
    monkeypatch.setattr(webui, "STRAT_DIR", strat)
    monkeypatch.setattr(webui, "WEBLOG_DIR", tmp_path / "weblogs")
    monkeypatch.setattr(registry, "DB_PATH", tmp_path / "registry.db")
    monkeypatch.setattr(webui, "JOBS", {})
    return TestClient(webui.app)


def add_run(tmp_path, name="r1"):
    run_dir = tmp_path / name
    run_dir.mkdir()
    (run_dir / "report.json").write_text(json.dumps({"name": name}))
    (run_dir / "report.html").write_text("<html>report</html>")
    registry.insert(
        {
            "ts": "2026-10-25",
            "name": name,
            "config_hash": name,
            "config_json": "{}",
            "run_dir": str(run_dir),
        }
    )


def test_index_and_config_listing(client):
    assert "<html" in client.get("/").text.lower()
    assert client.get("/api/configs").json() == ["a.yaml", "sub/b.yaml"]
    assert client.get("/api/config", params={"f": "a.yaml"}).text.startswith("name: a")


@pytest.mark.parametrize("f", ["../strategies_old/x.yaml", "../../etc/passwd", "a.py"])
def test_config_paths_stay_inside_strategies(client, f):
    assert client.get("/api/config", params={"f": f}).status_code == 400


def test_runs_detail_and_report(client, tmp_path):
    add_run(tmp_path)
    (row,) = client.get("/api/runs").json()
    assert row["name"] == "r1"
    detail = client.get(f"/api/run/{row['id']}").json()
    assert detail["report"] == {"name": "r1"} and detail["config_json"] == {}
    assert "report" in client.get(f"/report/{row['id']}").text
    assert client.get("/api/run/999").status_code == 404
    assert client.get("/report/999").status_code == 404


class FakeProc:
    def __init__(self, cmd, stdout, stderr, cwd):
        FakeProc.cmd = cmd
        stdout.write("running\n")
        stdout.close()

    def poll(self):
        return 0

    returncode = 0


def test_launch_saves_edit_and_starts_job(client, monkeypatch):
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProc)
    r = client.post(
        "/api/launch",
        json={"file": "a.yaml", "content": "name: a2\nsignal: s.py::f\n", "force": True},
    )
    assert r.status_code == 200
    assert (webui.STRAT_DIR / "a.yaml").read_text().startswith("name: a2")
    assert FakeProc.cmd[1:] == ["run", str(webui.STRAT_DIR / "a.yaml"), "--force"]
    log = client.get("/api/joblog", params={"id": r.json()["job"]}).json()
    assert log["text"] == "running\n" and log["running"] is False and log["rc"] == 0
    assert client.get("/api/joblog", params={"id": "nope"}).status_code == 404


@pytest.mark.parametrize(
    "body,code",
    [
        ({}, 422),
        ({"file": ""}, 422),
        ({"file": "a.yaml", "force": "maybe"}, 422),
        ({"file": "a.yaml", "content": "key: [unclosed"}, 400),
        ({"file": "../strategies_old/x.yaml"}, 400),
    ],
)
def test_launch_rejects_bad_bodies(client, monkeypatch, body, code):
    monkeypatch.setattr(webui.subprocess, "Popen", FakeProc)
    assert client.post("/api/launch", json=body).status_code == code
    assert (webui.STRAT_DIR / "a.yaml").read_text().startswith("name: a\n")
