"""End-to-end engine runs on a synthetic archive: config -> trades -> report
-> registry, plus walk-forward, the bt CLI and the run registry.

Run from the repo root: `uv run pytest backtest/tests/test_engine_runner.py`
"""

import json
import textwrap

import pandas as pd
import pytest

from engine import cli, registry, runner, walkforward
from engine import data as edata

SIGNAL = '''
import numpy as np


def entries(df, params):
    """Go long on the close of the bar labelled params["at"] every day."""
    hhmm = df["datetime"].dt.strftime("%H:%M").to_numpy()
    esig = (hhmm == params.get("at", "10:00")).astype(int)
    return {"esig": esig}
'''


@pytest.fixture
def engine_env(tmp_path, monkeypatch, synth):
    """Two symbols of 1m bars over Jan-Apr 2024, results and registry in tmp."""
    days = [d.date() for d in pd.bdate_range("2024-01-01", "2024-04-30")]
    idx = synth.nse_minutes(days)
    data_dir = tmp_path / "data" / "1m"
    for i, sym in enumerate(("AAA", "BBB")):
        synth.write_csv_gz(
            synth.random_walk_ohlc(idx, start=500.0, sigma=8e-4, seed=i), data_dir / f"{sym}.csv.gz"
        )
    ca = tmp_path / "ca_factors.csv"
    ca.write_text("symbol,date,factor,status\n")
    runs = tmp_path / "results" / "runs"

    monkeypatch.setattr(edata, "DATA_DIR", data_dir)
    monkeypatch.setattr(edata, "CACHE_DIR", tmp_path / "cache_1m")
    monkeypatch.setattr(edata, "CA_PATH", ca)
    monkeypatch.setattr(edata, "_ca_table", None)
    monkeypatch.setattr(runner, "RUNS_DIR", runs)
    monkeypatch.setattr(walkforward, "RUNS_DIR", runs)
    monkeypatch.setattr(registry, "DB_PATH", tmp_path / "registry.db")

    strat = tmp_path / "strategies"
    strat.mkdir()
    (strat / "daily10.py").write_text(SIGNAL)
    return strat


def write_config(strat, name="daily10_next_open", **extra):
    body = {
        "name": name,
        "universe": ["AAA", "BBB"],
        "timeframe": 15,
        "session_filter": True,
        "signal": "daily10.py::entries",
        "signal_params": {"at": "10:00"},
        "warmup": {"bars": 1},
        "exit": {"type": "next_open"},
        "costs": {"route": "futures"},
        "window": {"is": ["2024-01-01", "2024-03-15"], "oos": ["2024-03-15", "2026-12-31"]},
    }
    body.update(extra)
    path = strat / f"{name}.yaml"
    path.write_text(json.dumps(body))  # JSON is valid YAML
    return path


def test_load_config_merges_defaults_and_replaces_warmup(engine_env):
    cfg = runner.load_config(write_config(engine_env))
    assert cfg["notional"] == 100_000 and cfg["slippage_bp"] == 3
    assert cfg["entry"]["squareoff"] == "15:15"  # nested default kept
    assert cfg["warmup"] == {"bars": 1}  # replaced, not merged with {days: 30}


def test_load_config_requires_name_and_signal(tmp_path):
    p = tmp_path / "bad.yaml"
    p.write_text("universe: all210\n")
    with pytest.raises(ValueError, match="name, signal"):
        runner.load_config(p)


def test_config_hash_ignores_name_and_notes(engine_env):
    a = runner.load_config(write_config(engine_env, name="a"))
    b = runner.load_config(write_config(engine_env, name="b", notes="renamed"))
    assert runner.config_hash(a) == runner.config_hash(b)
    c = runner.load_config(write_config(engine_env, name="c", slippage_bp=5))
    assert runner.config_hash(a) != runner.config_hash(c)


def test_prepare_masks_shorts_warmup_and_dates():
    df = pd.DataFrame({"datetime": pd.date_range("2024-01-01 09:15", periods=6, freq="1D")})
    cfg = dict(runner.DEFAULTS, warmup={"bars": 2}, date_from="2024-01-02", date_to="2024-01-05")
    out = runner._prepare(df, {"esig": [1, -1, 1, -1, 1, 1]}, cfg)
    assert list(out["datetime"].dt.day) == [2, 3, 4]
    assert list(out["esig"]) == [0, 1, 0]  # bar 0-1 warmup, shorts dropped


@pytest.mark.parametrize(
    "extra,match",
    [
        ({"exit": {"type": "eod"}}, "per-fill cost route"),
        ({"exit": {"type": "next_open"}, "costs": {"route": "intraday_equity"}}, "roundtrip"),
        ({"instrument": {"type": "option"}}, "options_premium"),
    ],
)
def test_execute_rejects_incoherent_configs(engine_env, extra, match):
    cfg = runner.load_config(write_config(engine_env, **extra))
    with pytest.raises(ValueError, match=match):
        runner.execute(cfg, engine_env, log=lambda *a: None)


def test_execute_still_guards_configs_built_in_memory(engine_env):
    # load_config rejects an unknown exit type; execute() keeps its own check
    # for configs that walk-forward builds by editing a loaded dict
    cfg = runner.load_config(write_config(engine_env))
    cfg["exit"]["type"] = "teleport"
    with pytest.raises(ValueError, match="unknown exit type"):
        runner.execute(cfg, engine_env, log=lambda *a: None)


def test_run_writes_report_and_registry_then_dedups(engine_env):
    path = write_config(engine_env)
    logs = []
    report = runner.run(path, log=logs.append)
    head = report["summary"]["headline"]
    # one 10:00 signal per symbol per day, held to the next open
    assert head["trades"] > 120 and head["long_trades"] == head["trades"]
    assert report["summary"]["is"]["trades"] > 0 and report["summary"]["oos"]["trades"] > 0
    assert report["data_stamp"]["symbols_loaded"] == 2
    assert report["validated"] is False  # explicit symbol list, not liquid50

    run_dir = runner.RUNS_DIR / f"daily10_next_open_{report['config_hash'][:8]}"
    assert (run_dir / "report.json").exists() and (run_dir / "trades.csv.gz").exists()
    page = (run_dir / "report.html").read_text()
    assert "<html" in page.lower() and "daily10_next_open" in page

    rows = registry.list_runs()
    assert len(rows) == 1 and rows[0][2] == "daily10_next_open"
    assert registry.search("daily10")[0][0] == rows[0][0]

    assert runner.run(path, log=logs.append) is None  # house rule 6
    assert any("ALREADY TESTED" in m for m in logs)


def test_run_refuses_shorts_without_allow_short(engine_env):
    with pytest.raises(ValueError, match="allow_short"):
        runner.run(write_config(engine_env, side="both"), log=lambda *a: None)


def test_run_tune_purpose_cannot_reach_oos(engine_env):
    path = write_config(engine_env, purpose="tune", date_to="2024-04-01")
    with pytest.raises(ValueError, match="OOS"):
        runner.run(path, log=lambda *a: None)


def test_force_rerun_replaces_the_registry_row(engine_env):
    path = write_config(engine_env)
    runner.run(path, log=lambda *a: None)
    again = runner.run(path, force=True, log=lambda *a: None)
    assert again is not None
    rows = registry.list_runs()
    assert len(rows) == 1 and rows[0][9] == again["config_hash"]


def test_walk_forward_stitches_only_test_windows(engine_env):
    write_config(engine_env, name="wf_base")
    wf = engine_env / "wf.yaml"
    wf.write_text(
        textwrap.dedent(
            """
            name: wf_daily
            base: wf_base.yaml
            grid:
              signal_params.at: ["10:00", "11:00"]
            train_months: 1
            test_months: 1
            metric: avg_net_bps
            min_trades_per_window: 10
            """
        )
    )
    report = walkforward.run_wf(wf, log=lambda *a: None)
    windows = report["summary"]["windows"]
    assert [w["test"][:7] for w in windows] == ["2024-02", "2024-03", "2024-04"]
    assert all(w["winner"] in ("at=10:00", "at=11:00") for w in windows)
    # stitched curve holds test-window trades only: nothing from the first train span
    trades = pd.read_csv(
        walkforward.RUNS_DIR / f"wf_daily_{report['config_hash'][:8]}" / "trades.csv.gz"
    )
    assert trades["entry_time"].min() >= "2024-02-01"
    assert walkforward.run_wf(wf, log=lambda *a: None) is None  # dedup


def test_cli_lists_shows_and_compares_runs(engine_env, capsys):
    runner.run(write_config(engine_env, name="one"), log=lambda *a: None)
    runner.run(write_config(engine_env, name="two", slippage_bp=5), log=lambda *a: None)
    cli.main(["runs", "list"])
    out = capsys.readouterr().out
    assert "one" in out and "two" in out
    cli.main(["runs", "show", "1"])
    assert json.loads(capsys.readouterr().out)["config_json"]["name"] == "one"
    cli.main(["runs", "compare", "1", "2"])
    assert "slippage_bp" in capsys.readouterr().out
    cli.main(["runs", "search", "nothing-matches"])
    assert "(none)" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["runs", "show", "99"])


def test_skipped_symbols_are_reported_not_hidden(engine_env, caplog):
    (engine_env / "flaky.py").write_text(
        "def entries(df, params):\n    raise RuntimeError('signal bug')\n"
    )
    cfg = runner.load_config(
        write_config(engine_env, name="flaky", signal="flaky.py::entries", universe=["AAA", "NOPE"])
    )
    with caplog.at_level("INFO", logger="engine"):
        trades, stamp = runner.execute(cfg, engine_env)  # default log -> logging
    assert trades.empty
    assert stamp["symbols_skipped"] == {"AAA": "RuntimeError: signal bug", "NOPE": "no data"}
    assert "AAA: SKIP (signal bug)" in caplog.text and "NOPE: no data" in caplog.text


def test_cli_run_prints_progress_through_logging(engine_env, caplog):
    path = write_config(engine_env, name="cli_run")
    with caplog.at_level("INFO", logger="engine"):
        cli.main(["run", str(path)])
    assert "== cli_run ==" in caplog.text and "report:" in caplog.text
