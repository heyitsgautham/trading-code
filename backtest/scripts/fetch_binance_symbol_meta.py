#!/usr/bin/env python
"""Fetch Binance USDS-M per-symbol metadata needed for carry arithmetic (no
API key).

Carry P&L depends on facts that vary per symbol and are invisible in the
kline/funding CSVs alone - most importantly the funding interval, which is
8h for most symbols but 4h (or occasionally other values) for a minority;
treating every symbol as 8h silently doubles or halves the implied funding
APR for the exceptions.

Source (both live REST, no auth):
  https://fapi.binance.com/fapi/v1/exchangeInfo   - contracts, filters,
    onboardDate, status, tick size, min notional
  https://fapi.binance.com/fapi/v1/fundingInfo    - fundingIntervalHours,
    adjustedFundingRateCap/Floor (only listed for symbols with a NON-default
    interval or adjusted cap/floor; symbols absent from this endpoint use
    Binance's global default: 8h interval, +-0.75% cap/floor at the base
    tier - see DEFAULT_* below)

Output: backtest/data/crypto_symbol_meta.json - one record per USDT-margined
PERPETUAL contract (delivery/quarterly contracts excluded - they don't fund):
  {symbol: {status, onboard_date (ISO, UTC), tick_size, min_notional,
            funding_interval_hours, funding_rate_cap, funding_rate_floor,
            funding_info_source: "fundingInfo"|"default"}}
Also writes a top-level "_meta" key with fetch time and endpoint URLs.

This is a point-in-time snapshot (current exchangeInfo/fundingInfo only -
Binance does not serve historical values), so it should be re-fetched
whenever a backtest needs the CURRENT funding-interval assumption refreshed;
it is not a historical record of interval changes.

Usage:
    fetch_binance_symbol_meta.py [--out backtest/data/crypto_symbol_meta.json]
"""
import argparse
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

EXCHANGE_INFO_URL = "https://fapi.binance.com/fapi/v1/exchangeInfo"
FUNDING_INFO_URL = "https://fapi.binance.com/fapi/v1/fundingInfo"
DEFAULT_OUT = Path(__file__).resolve().parents[1] / "data" / "crypto_symbol_meta.json"

# Binance's documented global default when a symbol has no fundingInfo
# override: 8h settlement, +-0.75% cap/floor per interval at the base tier.
DEFAULT_FUNDING_INTERVAL_HOURS = 8
DEFAULT_FUNDING_RATE_CAP = 0.0075
DEFAULT_FUNDING_RATE_FLOOR = -0.0075


def fetch_json(url):
    req = urllib.request.Request(url, headers={"User-Agent": "fetch_binance_symbol_meta/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read())


def extract_filter(filters, filter_type, key):
    for f in filters:
        if f.get("filterType") == filter_type:
            return f.get(key)
    return None


def build_meta():
    exch = fetch_json(EXCHANGE_INFO_URL)
    funding = fetch_json(FUNDING_INFO_URL)
    funding_by_symbol = {f["symbol"]: f for f in funding}

    out = {}
    n_perp = 0
    n_non_default_interval = 0
    for s in exch["symbols"]:
        if s.get("contractType") != "PERPETUAL" or s.get("quoteAsset") != "USDT":
            continue
        n_perp += 1
        sym = s["symbol"]
        tick_size = extract_filter(s["filters"], "PRICE_FILTER", "tickSize")
        min_notional = extract_filter(s["filters"], "MIN_NOTIONAL", "notional")
        onboard_ms = s.get("onboardDate")
        onboard_iso = (datetime.fromtimestamp(onboard_ms / 1000, tz=timezone.utc)
                        .strftime("%Y-%m-%d %H:%M:%S")) if onboard_ms else None

        fi = funding_by_symbol.get(sym)
        if fi:
            interval = fi["fundingIntervalHours"]
            cap = float(fi["adjustedFundingRateCap"])
            floor = float(fi["adjustedFundingRateFloor"])
            source = "fundingInfo"
        else:
            interval = DEFAULT_FUNDING_INTERVAL_HOURS
            cap = DEFAULT_FUNDING_RATE_CAP
            floor = DEFAULT_FUNDING_RATE_FLOOR
            source = "default"
        if interval != DEFAULT_FUNDING_INTERVAL_HOURS:
            n_non_default_interval += 1

        out[sym] = {
            "status": s.get("status"),
            "onboard_date": onboard_iso,
            "tick_size": float(tick_size) if tick_size is not None else None,
            "min_notional": float(min_notional) if min_notional is not None else None,
            "funding_interval_hours": interval,
            "funding_rate_cap": cap,
            "funding_rate_floor": floor,
            "funding_info_source": source,
        }

    print(f"{n_perp} USDT perpetual contracts | "
          f"{n_non_default_interval} with non-default (!=8h) funding interval", flush=True)
    return out


def parse_args():
    p = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", default=str(DEFAULT_OUT), help=f"output path (default {DEFAULT_OUT})")
    return p.parse_args()


def main():
    args = parse_args()
    meta = build_meta()
    non_default = sorted(sym for sym, m in meta.items()
                          if m["funding_interval_hours"] != DEFAULT_FUNDING_INTERVAL_HOURS)
    payload = {
        "_meta": {
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "sources": [EXCHANGE_INFO_URL, FUNDING_INFO_URL],
            "n_symbols": len(meta),
            "n_non_default_funding_interval": len(non_default),
            "non_default_funding_interval_symbols": non_default,
        },
        "symbols": meta,
    }
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2))
    print(f"wrote {out_path} ({len(meta)} symbols)", flush=True)


if __name__ == "__main__":
    main()
