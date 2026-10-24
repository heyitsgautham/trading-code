#!/usr/bin/env python3
"""Events calendar: upcoming results/board meetings (NSE event-calendar API,
filtered to the F&O universe) + macro dates (macro_events.json, hand-maintained).

Usage:
    python3.11 calendar_events.py             # next 14 days, table to stdout
    python3.11 calendar_events.py --digest    # today+tomorrow -> stdout + Telegram
                                              # (Telegram only if config.json present)

Also the veto feed: `upcoming(days)` returns machine-readable events so the
future orchestrator can pause entries on names with results that day.
"""

import argparse
import json
from datetime import date, datetime, timedelta
from pathlib import Path

from curl_cffi import requests as cr

BASE = Path(__file__).resolve().parent
API = "https://www.nseindia.com/api/event-calendar"
REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-event-calendar"


def load_universe():
    """F&O symbols from the 1m archive, else the liquid-universe list.

    Neither file ships with the repo. Without them the calendar still lists
    macro events, and corporate events are skipped instead of crashing.
    """
    d1m = BASE.parent / "backtest" / "data" / "1m"
    if d1m.is_dir():
        syms = {p.name.split(".")[0] for p in d1m.glob("*.csv.gz")}
        if syms:
            return syms
    liq = BASE.parent / "backtest" / "results" / "liquid_universe.json"
    if liq.exists():
        return set(json.loads(liq.read_text()))
    return set()


def fetch_corporate():
    s = cr.Session(impersonate="chrome")
    s.get("https://www.nseindia.com", timeout=25)
    r = s.get(API, headers={"Referer": REFERER}, timeout=25)
    r.raise_for_status()
    return r.json()


def upcoming(days=14):
    """[{date, kind, symbol|None, name, company, detail, liquid}] for the next
    `days` days, sorted. `liquid` = in the top-50 tradeable universe."""
    universe = load_universe()
    corporate = fetch_corporate() if universe else []
    try:
        liq50 = set(
            json.loads((BASE.parent / "backtest" / "results" / "liquid_universe.json").read_text())[
                :50
            ]
        )
    except OSError:
        liq50 = set()
    today = date.today()
    horizon = today + timedelta(days=days)
    out = []
    for e in corporate:
        try:
            d = datetime.strptime(e["date"], "%d-%b-%Y").date()
        except (ValueError, KeyError):
            continue
        if today <= d <= horizon and e.get("symbol") in universe:
            out.append(
                {
                    "date": d.isoformat(),
                    "kind": "results",
                    "symbol": e["symbol"],
                    "name": e.get("purpose", ""),
                    "company": e.get("company", ""),
                    "detail": e.get("bm_desc", ""),
                    "liquid": e["symbol"] in liq50,
                }
            )
    macro = json.loads((BASE / "macro_events.json").read_text())["events"]
    for e in macro:
        if today <= date.fromisoformat(e["date"]) <= horizon:
            out.append(
                {
                    "date": e["date"],
                    "kind": "macro",
                    "symbol": None,
                    "name": e["name"] + (" [verify]" if e.get("verify") else ""),
                    "company": "",
                    "detail": "",
                    "liquid": False,
                }
            )
    return sorted(out, key=lambda x: (x["date"], x["kind"], x["symbol"] or ""))


def fmt(events):
    lines, cur = [], None
    for e in events:
        if e["date"] != cur:
            cur = e["date"]
            lines.append(f"\n📅 {datetime.fromisoformat(cur):%a %d %b}")
        tag = e["symbol"] or "MACRO"
        lines.append(f"  {tag:14s} {e['name']}")
    return "\n".join(lines).strip()


def send_telegram(text):
    cfg_path = BASE / "config.json"
    if not cfg_path.exists():
        print("(config.json missing — not sent to Telegram)")
        return
    import requests

    cfg = json.loads(cfg_path.read_text())
    r = requests.post(
        f"https://api.telegram.org/bot{cfg['telegram_bot_token']}/sendMessage",
        json={"chat_id": cfg["telegram_chat_id"], "text": text},
        timeout=20,
    )
    print("telegram:", r.status_code)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--digest", action="store_true", help="today+tomorrow, send to Telegram if configured"
    )
    ap.add_argument(
        "--tomorrow", action="store_true", help="T-1 alert: tomorrow's events only; silent if none"
    )
    ap.add_argument("--days", type=int, default=14)
    args = ap.parse_args()

    if args.tomorrow:
        tmrw = (date.today() + timedelta(days=1)).isoformat()
        events = [e for e in upcoming(1) if e["date"] == tmrw]
        if not events:
            print(f"no events tomorrow ({tmrw}) — nothing sent")
            return
        text = fmt(events)
        print(text)
        send_telegram("📢 Tomorrow on the calendar\n\n" + text)
        return

    events = upcoming(2 if args.digest else args.days)
    text = fmt(events) or "no universe events in window"
    print(text)
    if args.digest:
        send_telegram("🗓 Events digest\n\n" + text)


if __name__ == "__main__":
    main()
