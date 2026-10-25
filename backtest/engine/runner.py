"""Runner: YAML config -> engine -> trades + report + registry row."""

import hashlib
import json
import logging
import time
from collections.abc import Callable
from datetime import datetime
from datetime import time as dtime
from pathlib import Path

import numpy as np
import pandas as pd
import yaml

from . import costs as costs_mod
from . import metrics, registry
from .data import RUNS_DIR, load_1m, oos_lockout, resample, universe
from .report import render_html
from .schema import validate_config
from .signals import load_signal
from .types import DataStamp

logger = logging.getLogger("engine")

DEFAULTS = {
    "universe": "all210",
    "timeframe": 15,
    "session_filter": False,
    "data": {"ca_adjust": True, "muhurat_filter": True, "cache": True},
    "signal_params": {},
    "warmup": {"days": 30},
    "min_bars": 0,
    "side": "long",
    "allow_short": False,
    "entry": {
        "window": None,
        "max_per_day": 0,
        "squareoff": "15:15",
        "require_same_day_entry": False,
    },
    "exit": {"type": "eod"},
    "costs": {"route": "futures"},
    "slippage_bp": 3,
    "qty_from_slipped": True,
    "notional": 100_000,
    "window": {"is": ["2022-01-01", "2025-01-01"], "oos": ["2025-01-01", "2026-12-31"]},
    "date_from": None,
    "date_to": None,
    "purpose": "research",
}


def _merge(base, override):
    out = dict(base)
    for k, v in override.items():
        out[k] = _merge(base[k], v) if isinstance(v, dict) and isinstance(base.get(k), dict) else v
    return out


def load_config(path):
    cfg = yaml.safe_load(Path(path).read_text())
    if "name" not in cfg or "signal" not in cfg:
        raise ValueError("config needs at least: name, signal")
    merged = _merge(DEFAULTS, cfg)
    if "warmup" in cfg:  # replace, don't merge — {bars: N} must not
        merged["warmup"] = cfg["warmup"]  # inherit the default {days: 30}
    validate_config(merged)  # typed check only; the dict itself is returned
    return merged


def config_hash(cfg):
    body = {k: v for k, v in cfg.items() if k not in ("name", "notes")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def _t(s):
    return dtime(*map(int, s.split(":")))


def _prepare(df, sigs, cfg):
    """Attach signal columns, apply warmup + date trims (backtest.py order)."""
    df = df.copy()
    esig = np.asarray(sigs["esig"]).copy()
    sig = sigs.get("sig")
    df["signal"] = esig if sig is None else np.asarray(sig)

    if cfg["side"] == "long" and not cfg["allow_short"]:
        esig = np.where(esig > 0, esig, 0)
    elif cfg["side"] == "short":
        esig = np.where(esig < 0, esig, 0)

    wu = cfg["warmup"] or {}
    if wu.get("bars"):
        esig[: int(wu["bars"])] = 0
    df["esig"] = esig

    start = None
    if wu.get("days"):
        start = df["datetime"].min() + pd.Timedelta(int(wu["days"]), unit="D")
    if cfg.get("date_from"):
        df_from = pd.Timestamp(cfg["date_from"])
        start = df_from if start is None else max(start, df_from)
    if start is not None:
        df = df[df["datetime"] >= start]
    if cfg.get("date_to"):
        df = df[df["datetime"] < pd.Timestamp(cfg["date_to"])]
    return df.reset_index(drop=True)


def execute(
    cfg: dict, config_dir: str | Path, log: Callable[[str], None] | None = None
) -> tuple[pd.DataFrame, DataStamp]:
    """Run one resolved config in-memory -> (trades_df, data_stamp).
    No registry, no report — run() and walkforward both build on this."""
    from .sim import simulate_flip_close, simulate_intraday, simulate_next_open

    route = costs_mod.route(cfg["costs"]["route"])
    exit_type = cfg["exit"]["type"]
    slip = cfg["slippage_bp"] / 1e4
    ew = cfg["entry"].get("window")

    instrument = cfg.get("instrument") or {}
    if instrument.get("type") == "option":
        from .options import simulate_option_intraday

        if cfg["costs"]["route"] != "options_premium":
            raise ValueError("instrument=option needs costs route options_premium")
        if exit_type not in ("prem_sl_tp", "eod", "next_open"):
            raise ValueError(f"instrument=option: unknown exit type {exit_type}")
        p = {
            "side": instrument.get("side", "CALL"),
            "flag": instrument.get("flag", "MONTH"),
            "exit_type": exit_type,
            "sl": cfg["exit"].get("sl", 0.40),
            "tp": cfg["exit"].get("tp", 1.00),
            "min_premium": instrument.get("min_premium", 0.5),
            "sq_time": _t(cfg["entry"].get("squareoff", "15:15")),
            "rt_costs": route["fn"],
            "log": log,
            # premium slippage is opt-in: slippage_bp>0 makes option buys pay
            # (1+slip) and sells receive (1-slip); 0 reproduces legacy numbers
            "slip": slip if cfg["slippage_bp"] > 0 else 0.0,
        }
        sim = simulate_option_intraday
    elif exit_type == "next_open":
        if route["style"] != "roundtrip":
            raise ValueError(
                f"exit=next_open needs a roundtrip cost route, got {cfg['costs']['route']}"
            )
        p = {
            "slip": slip,
            "notional": cfg["notional"],
            "rt_costs": route["fn"],
            "qty_from_slipped": cfg["qty_from_slipped"],
            "require_same_day_entry": cfg["entry"].get("require_same_day_entry", False),
            "entry_window": (_t(ew[0]), _t(ew[1])) if ew else None,
        }
        sim = simulate_next_open
    elif exit_type == "flip_close":
        if route["style"] != "roundtrip":
            raise ValueError("exit=flip_close needs a roundtrip cost route")
        p = {"slip": slip, "notional": cfg["notional"], "rt_costs": route["fn"]}
        sim = simulate_flip_close
    elif exit_type in ("eod", "flip", "sl_tp", "trail"):
        if route["style"] != "fill":
            raise ValueError(
                f"exit={exit_type} needs a per-fill cost route "
                f"(intraday_equity), got {cfg['costs']['route']}"
            )
        w0, w1 = ew or ["09:15", "14:30"]
        p = {
            "exit_type": exit_type,
            "estart": _t(w0),
            "cutoff": _t(w1),
            "sq_time": _t(cfg["entry"].get("squareoff", "15:15")),
            "sl": cfg["exit"].get("sl", 0.005),
            "tp": cfg["exit"].get("tp", 0.010),
            "trail": cfg["exit"].get("trail", 0.0075),
            "slip": slip,
            "notional": cfg["notional"],
            "max_per_day": cfg["entry"].get("max_per_day", 0),
            "fill_costs": route["fn"],
        }
        sim = simulate_intraday
    else:
        raise ValueError(f"unknown exit type: {exit_type}")

    log = log or logger.info
    signal_fn = load_signal(cfg["signal"], config_dir)
    syms = universe(cfg["universe"])

    dflags = cfg["data"]
    all_trades, last_bar, n_loaded = [], None, 0
    skipped = {}  # symbol -> why it contributed no trades (missing data or an error)
    for k, sym in enumerate(syms, 1):
        try:
            df = resample(
                load_1m(
                    sym,
                    ca_adjust=dflags["ca_adjust"],
                    muhurat_filter=dflags["muhurat_filter"],
                    cache=dflags["cache"],
                ),
                cfg["timeframe"],
                cfg["session_filter"],
            )
            if cfg["min_bars"] and len(df) < cfg["min_bars"]:
                continue
            sigs = signal_fn(df, cfg["signal_params"])
            df = _prepare(df, sigs, cfg)
            if df.empty:
                continue
            n_loaded += 1
            mx = df["datetime"].max()
            last_bar = mx if last_bar is None else max(last_bar, mx)
            if instrument.get("type") == "option":
                from .options import SymbolOptions

                p = dict(p, opts=SymbolOptions(sym, p["flag"]))
            all_trades.extend(sim(sym, df, p))
        except FileNotFoundError:
            log(f"  {sym}: no data, skipped")
            skipped[sym] = "no data"
        except Exception as e:
            # one bad symbol must not kill a 210-symbol run, but it must not
            # vanish either: the traceback is logged and the report lists it
            log(f"  {sym}: SKIP ({e})")
            logger.debug("symbol %s failed", sym, exc_info=True)
            skipped[sym] = f"{type(e).__name__}: {e}"
        if k % 40 == 0 or k == len(syms):
            log(f"  ({k}/{len(syms)}) {sym}  trades so far {len(all_trades):,}")

    from .data import CA_PATH

    ca_sha = hashlib.sha256(CA_PATH.read_bytes()).hexdigest()[:12]
    data_stamp: DataStamp = {
        "data_dir": "data/1m",
        "symbols_loaded": n_loaded,
        "symbols_skipped": skipped,
        "last_bar": str(last_bar),
        "ca_table_sha": ca_sha,
        "flags": dflags,
        "engine": "0.1.0",
    }
    return pd.DataFrame(all_trades), data_stamp


def run(
    config_path: str | Path, force: bool = False, log: Callable[[str], None] | None = None
) -> dict | None:
    log = log or logger.info
    cfg = load_config(config_path)
    name = cfg["name"]

    # house rule 4: long-only default
    if cfg["side"] in ("both", "short") and not cfg["allow_short"]:
        raise ValueError(
            f"side={cfg['side']} requires allow_short: true "
            "(every short-side variant tested loses — RESEARCH-LOG)"
        )
    if cfg["allow_short"]:
        log(
            f"WARNING [{name}]: shorts enabled — every short-side family tested "
            "loses OOS (RESEARCH-LOG). This run is for research/parity only."
        )

    h = config_hash(cfg)
    prior = registry.find(h)
    if prior and not force:
        log(f"ALREADY TESTED: run #{prior[0]} '{prior[2]}' at {prior[1]} -> {prior[3]}")
        log("(house rule 6: registry dedup. Use --force to re-run.)")
        return None

    date_from, date_to = oos_lockout(cfg)  # house rule 2
    cfg["date_from"], cfg["date_to"] = date_from, date_to

    t0 = time.time()
    trades, data_stamp = execute(cfg, Path(config_path).resolve().parent, log)
    summary = metrics.summarize(trades, cfg)
    validated = (
        cfg["universe"] == "liquid50" and cfg["slippage_bp"] >= 3 and cfg["side"] == "long"
    )  # house rule 5
    exit_type = cfg["exit"]["type"]

    run_dir = RUNS_DIR / f"{name}_{h[:8]}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if not trades.empty:
        trades.to_csv(run_dir / "trades.csv.gz", index=False, compression="gzip")
    report = {
        "name": name,
        "config_hash": h,
        "config": cfg,
        "summary": summary,
        "validated": validated,
        "data_stamp": data_stamp,
        "ts": datetime.now().isoformat(timespec="seconds"),
        "runtime_s": round(time.time() - t0, 1),
    }
    (run_dir / "report.json").write_text(json.dumps(report, indent=1, default=str))
    (run_dir / "report.html").write_text(render_html(report))

    head = summary["headline"]
    registry.insert(
        {
            "ts": report["ts"],
            "name": name,
            "config_hash": h,
            "config_json": json.dumps(cfg, default=str),
            "universe": str(cfg["universe"]),
            "timeframe": cfg["timeframe"],
            "exit_type": exit_type,
            "costs_route": cfg["costs"]["route"],
            "slippage_bp": cfg["slippage_bp"],
            "purpose": cfg["purpose"],
            "trades": head.get("trades", 0),
            "net_bps": head.get("avg_net_bps"),
            "pf": head.get("profit_factor"),
            "tstat": head.get("tstat"),
            "total_net": head.get("total_net"),
            "max_dd": head.get("max_drawdown"),
            "win_rate": head.get("win_rate_pct"),
            "oos_net_bps": summary.get("oos", {}).get("avg_net_bps"),
            "validated": int(validated),
            "run_dir": str(run_dir),
            "data_stamp": json.dumps(data_stamp),
        }
    )

    log(
        f"\n== {name} ==  trades={head.get('trades', 0):,}  "
        f"net={head.get('avg_net_bps')}bps  PF={head.get('profit_factor')}  "
        f"t={head.get('tstat')}  total={head.get('total_net'):,}  "
        f"{'VALIDATED' if validated else 'not validated (needs liquid50 + >=3bp slip)'}"
    )
    log(f"report: {run_dir / 'report.html'}")
    return report
