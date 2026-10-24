"""Backtest engine web UI — FastAPI on :9100, one HTML page, vanilla JS
(same pattern as the other dashboards; no build tooling).

Run:  ./bt web        (or  python3.11 -m engine.webui)

Endpoints:
  GET  /                     the page
  GET  /api/runs             registry rows (newest first)
  GET  /api/run/{id}         registry row + full report.json
  GET  /report/{id}          that run's report.html (for the iframe)
  GET  /api/configs          yaml files under strategies/
  GET  /api/config?f=        one config's text
  POST /api/launch           {file, content, force} -> save + run in subprocess
  GET  /api/joblog?id=&pos=  incremental job log tail
"""

import json
import subprocess
import time
import uuid
from pathlib import Path

import uvicorn
import yaml
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse
from pydantic import BaseModel, Field

from . import registry
from .data import HERE, RUNS_DIR

STRAT_DIR = HERE / "strategies"
WEBLOG_DIR = RUNS_DIR / "_weblogs"
PAGE = Path(__file__).parent / "web.html"
PORT = 9100

app = FastAPI(title="backtest engine")
JOBS: dict[str, dict] = {}


class LaunchRequest(BaseModel):
    """Body of POST /api/launch, as sent by web.html."""

    file: str = Field(min_length=1, max_length=255)
    content: str | None = Field(default=None, max_length=200_000)
    force: bool = False


def _safe_config(f):
    """Resolve a config filename inside strategies/ only.

    is_relative_to, not a string-prefix check: "../strategies_old/x.yaml"
    resolves to a sibling whose path starts with the same characters.
    """
    root = STRAT_DIR.resolve()
    p = (STRAT_DIR / f).resolve()
    if not p.is_relative_to(root) or p.suffix != ".yaml":
        raise HTTPException(400, "config must be a .yaml under strategies/")
    return p


@app.get("/", response_class=HTMLResponse)
def index():
    return PAGE.read_text()


@app.get("/api/runs")
def runs(limit: int = 100):
    cols = [
        "id",
        "ts",
        "name",
        "trades",
        "net_bps",
        "pf",
        "tstat",
        "oos_net_bps",
        "validated",
        "config_hash",
    ]
    return [dict(zip(cols, r)) for r in registry.list_runs(limit)]


@app.get("/api/run/{run_id}")
def run_detail(run_id: int):
    row = registry.get(run_id)
    if not row:
        raise HTTPException(404, f"no run #{run_id}")
    d = dict(row)
    d["config_json"] = json.loads(d["config_json"])
    rj = Path(d["run_dir"]) / "report.json"
    d["report"] = json.loads(rj.read_text()) if rj.exists() else None
    return d


@app.get("/report/{run_id}")
def report(run_id: int):
    row = registry.get(run_id)
    if not row:
        raise HTTPException(404, f"no run #{run_id}")
    f = Path(row["run_dir"]) / "report.html"
    if not f.exists():
        raise HTTPException(404, "report.html missing")
    return FileResponse(f)


@app.get("/api/configs")
def configs():
    return sorted(str(p.relative_to(STRAT_DIR)) for p in STRAT_DIR.rglob("*.yaml"))


@app.get("/api/config", response_class=PlainTextResponse)
def config(f: str):
    return _safe_config(f).read_text()


@app.post("/api/launch")
def launch(body: LaunchRequest):
    p = _safe_config(body.file)
    if body.content:
        try:
            yaml.safe_load(body.content)
        except yaml.YAMLError as e:
            raise HTTPException(400, f"config is not valid YAML: {e}") from e
        p.write_text(body.content)  # the browser-edited yaml
    mode = "wf" if "\nbase:" in p.read_text() or p.read_text().startswith("base:") else "run"
    job = uuid.uuid4().hex[:8]
    WEBLOG_DIR.mkdir(parents=True, exist_ok=True)
    logf = WEBLOG_DIR / f"{job}.log"
    cmd = [str(HERE / "bt"), mode, str(p)] + (["--force"] if body.force else [])
    proc = subprocess.Popen(cmd, stdout=open(logf, "w"), stderr=subprocess.STDOUT, cwd=str(HERE))
    JOBS[job] = {"proc": proc, "log": logf, "config": str(p), "t0": time.time()}
    return {"job": job}


@app.get("/api/joblog")
def joblog(id: str, pos: int = 0):
    j = JOBS.get(id)
    if not j:
        raise HTTPException(404, "unknown job")
    text = ""
    if j["log"].exists():
        with open(j["log"]) as fh:
            fh.seek(pos)
            text = fh.read()
            pos = fh.tell()
    running = j["proc"].poll() is None
    return {
        "text": text,
        "pos": pos,
        "running": running,
        "rc": None if running else j["proc"].returncode,
    }


def main():
    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")


if __name__ == "__main__":
    main()
