#!/usr/bin/env python3
"""News alert system — RSS feeds -> Claude Haiku classification -> Telegram + news_history.jsonl.

Capture-first (paper/monitor phase): every classified headline is appended to
news_history.jsonl (the flywheel file — append-only, committed). Only
high-confidence directional items are pushed to Telegram. Direction claims are
UNVALIDATED until backtested against the 1m archive — treat alerts as context,
not trade triggers.

Usage:
    python3.11 news_alert.py --once     # single cycle (testing)
    python3.11 news_alert.py            # poll loop (default every 10 min)

Env knobs: NEWS_POLL_SECONDS (600), NEWS_MAX_AGE_MIN (120), NEWS_MODEL.
"""

import argparse
import json
import logging
import os
import sys
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

# The repo root holds common/, shared by every live service.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import anthropic
import feedparser
import requests
from pydantic import BaseModel, ValidationError

from common.logging_setup import configure as configure_logging  # noqa: E402

BASE = Path(__file__).resolve().parent
CONFIG_PATH = BASE / "config.json"
SEEN_PATH = BASE / "seen_state.json"
HISTORY_PATH = BASE / "news_history.jsonl"

IST = timezone(timedelta(hours=5, minutes=30))
UA = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7)"}

MODEL = os.environ.get("NEWS_MODEL", "claude-haiku-4-5")
POLL_SECONDS = int(os.environ.get("NEWS_POLL_SECONDS", "600"))
MAX_AGE_MIN = int(os.environ.get("NEWS_MAX_AGE_MIN", "120"))
BATCH_SIZE = 40  # headlines per LLM call
MAX_ALERTS_PER_CYCLE = 8  # telegram flood guard
SEEN_RETENTION_DAYS = 3

# verified live 2026-07-10 (business-standard dropped: 403)
FEEDS = {
    "MC-buzzing": "https://www.moneycontrol.com/rss/buzzingstocks.xml",
    "MC-business": "https://www.moneycontrol.com/rss/business.xml",
    "MC-economy": "https://www.moneycontrol.com/rss/economy.xml",
    "MC-markets": "https://www.moneycontrol.com/rss/marketreports.xml",
    "ET-markets": "https://economictimes.indiatimes.com/markets/rssfeeds/1977021501.cms",
    "Mint-markets": "https://www.livemint.com/rss/markets",
    "Investing": "https://www.investing.com/rss/news_25.rss",
}

MACRO = ["NIFTY", "BANKNIFTY", "SENSEX", "GOLD", "CRUDE", "USDINR"]

# ---- NSE filings fast lane (poll exchange source directly, ~20s from disclosure)
FAST_POLL_SECONDS = int(os.environ.get("NEWS_FAST_POLL_SECONDS", "90"))
NSE_ANN_URL = "https://www.nseindia.com/api/corporate-announcements?index=equities"
NSE_REFERER = "https://www.nseindia.com/companies-listing/corporate-filings-announcements"
# Set from backtest verdict (backtest/results/news_drift_report.json, phase C):
# only these event sources produce fast-lane alerts; everything is still logged.
FAST_LANE_ENABLED = os.environ.get("NEWS_FAST_LANE", "1") == "1"
# noise categories never worth classifying — keep in sync with
# backtest/news_classify.py DROP_EXACT (that list is the tested master)
FAST_LANE_NOISE = {
    "Loss of share certificate",
    "Duplicate share certificate",
    "Certificate under SEBI (Depositories and Participants) Regulations, 2018",
    "Closure of trading window",
    "Trading Window",
    "Newspaper Advertisements",
    "Annual General Meeting",
    "Shareholders meeting",
    "Postal Ballot",
    "Record Date",
    "Book Closure",
    "Related Party Transaction",
    "ESOP/ESPS/SBEB Scheme",
    "Change in Company Secretary/Compliance Officer",
    "Registrar and Share Transfer Agent",
    "Investor Presentation",
    "Communication to shareholders as per Reg 30",
    "Integrated Filing- Governance",
    "Disclosure under SEBI Takeover Regulations",
    "Schedule of Analysts/Institutional Investor Meet/Con. Call",
    "Recording of Analysts/Institutional Investor Meet/Con. Call",
    "Transcript of Analysts/Institutional Investor Meet/Con. Call",
    "Board Meeting Intimation",
    "Daily Buy Back of securities",
    "Price movement",
    "Spurt in Volume",
    "News Verification",
    "Clarification",
}

CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "integer"},
                    "relevant": {"type": "boolean"},
                    "symbols": {"type": "array", "items": {"type": "string"}},
                    "direction": {"type": "string", "enum": ["up", "down", "unclear"]},
                    "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                    "reason": {"type": "string"},
                },
                "required": ["id", "relevant", "symbols", "direction", "confidence", "reason"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}


logger = logging.getLogger("news-alerts")


def log(msg):
    logger.info(msg)


class Classification(BaseModel):
    """One headline's verdict from the classifier (mirrors CLASSIFY_SCHEMA).

    The model is asked for this shape, but its output is still untrusted
    input: one malformed item must not take the rest of the batch with it.
    """

    id: int
    relevant: bool
    symbols: list[str]
    direction: Literal["up", "down", "unclear"]
    confidence: Literal["high", "medium", "low"]
    reason: str


def load_config():
    if not CONFIG_PATH.exists():
        sys.exit("config.json missing — copy config.example.json and fill it in (see README.md)")
    return json.loads(CONFIG_PATH.read_text())


def load_universe():
    """NSE F&O cash symbols from the committed 1m archive; fallback to liquid-50."""
    d1m = BASE.parent / "backtest" / "data" / "1m"
    if d1m.is_dir():
        syms = sorted(p.name.split(".")[0] for p in d1m.glob("*.csv.gz"))
        if syms:
            return syms
    liq = BASE.parent / "backtest" / "results" / "liquid_universe.json"
    return sorted(json.loads(liq.read_text()))


def build_system_prompt(universe):
    return f"""You are a news classifier for an Indian retail NSE F&O trader.

Trader's stock universe (NSE tickers): {", ".join(universe)}
Macro instruments: {", ".join(MACRO)}.

You receive a JSON list of news headlines. Classify each one:

- relevant: true ONLY if the news is likely to move the price of specific universe
  stocks or macro instruments within the next few days. Noise (relevant=false):
  analyst stock picks / "stocks to watch" listicles, technical-analysis calls,
  opinion or educational pieces, IPO GMP chatter, mutual fund news, personal
  finance, rehashes of old news, generic daily market wrap-ups.
- symbols: exact ticker(s) from the universe list, and/or macro instrument names.
  Map company names to their NSE ticker. Empty list if not relevant.
- direction: expected PRICE direction of those symbols ("up"/"down"/"unclear").
- confidence: "high" only for clear, material, price-moving events — earnings
  surprises, large order wins/losses, regulatory action, M&A, guidance changes,
  major macro surprises (rate decisions, inflation shocks). Otherwise medium/low.
- reason: one short sentence — what happened and why the symbols should move.

Return JSON matching the given schema, one item per input id."""


# ---------------------------------------------------------------- feeds

_nse_session = None


def fetch_nse_filings(universe):
    """Fast lane: today's NSE corporate filings for universe symbols, as feed entries."""
    global _nse_session
    from curl_cffi import requests as cr

    for attempt in range(2):
        try:
            if _nse_session is None:
                _nse_session = cr.Session(impersonate="chrome")
                _nse_session.get("https://www.nseindia.com", timeout=20)
            r = _nse_session.get(NSE_ANN_URL, headers={"Referer": NSE_REFERER}, timeout=25)
            r.raise_for_status()
            rows = r.json()
            break
        except Exception:
            _nse_session = None
            if attempt:
                raise
    out = []
    for x in rows if isinstance(rows, list) else []:
        sym = x.get("symbol")
        if sym not in universe or (x.get("desc") or "") in FAST_LANE_NOISE:
            continue
        try:
            pub = datetime.strptime(x["an_dt"], "%d-%b-%Y %H:%M:%S").replace(tzinfo=IST)
        except (KeyError, ValueError):
            pub = None
        out.append(
            {
                "guid": f"nse-{x.get('seq_id')}",
                "title": f"{sym}: {x.get('desc') or ''} — {(x.get('attchmntText') or '')[:250]}",
                "link": x.get("attchmntFile", ""),
                "published": pub.astimezone(UTC) if pub else None,
                "source": "NSE-filing",
            }
        )
    return out


def fetch_entries(name, url):
    """Return [{guid, title, link, published(utc dt|None), source}] for one feed."""
    resp = requests.get(url, headers=UA, timeout=20)
    resp.raise_for_status()
    parsed = feedparser.parse(resp.content)
    out = []
    for e in parsed.entries:
        title = (e.get("title") or "").strip()
        if not title:
            continue
        pub = None
        t = e.get("published_parsed") or e.get("updated_parsed")
        if t:
            pub = datetime(*t[:6], tzinfo=UTC)
        out.append(
            {
                "guid": e.get("id") or e.get("link") or title,
                "title": title,
                "link": e.get("link", ""),
                "published": pub,
                "source": name,
            }
        )
    return out


def load_seen():
    if SEEN_PATH.exists():
        return json.loads(SEEN_PATH.read_text())
    return {}


def save_seen(seen):
    cutoff = (datetime.now(UTC) - timedelta(days=SEEN_RETENTION_DAYS)).isoformat()
    seen = {k: v for k, v in seen.items() if v >= cutoff}
    SEEN_PATH.write_text(json.dumps(seen))
    return seen


# ---------------------------------------------------------------- classify


def classify(client, system_prompt, entries):
    """Classify entries via Claude; returns {index: result_dict}. Raises on API error."""
    results = {}
    for start in range(0, len(entries), BATCH_SIZE):
        batch = entries[start : start + BATCH_SIZE]
        payload = json.dumps(
            [
                {"id": start + i, "title": e["title"], "source": e["source"]}
                for i, e in enumerate(batch)
            ],
            ensure_ascii=False,
        )
        resp = client.messages.create(
            model=MODEL,
            max_tokens=8000,
            system=system_prompt,
            messages=[{"role": "user", "content": payload}],
            output_config={"format": {"type": "json_schema", "schema": CLASSIFY_SCHEMA}},
        )
        if resp.stop_reason == "max_tokens":
            logger.warning("classification truncated (batch at %d), skipping batch", start)
            continue
        text = next(b.text for b in resp.content if b.type == "text")
        try:
            items = json.loads(text)["items"]
        except (ValueError, KeyError, TypeError) as e:
            logger.warning("unparseable classification (batch at %d): %s; skipping batch", start, e)
            continue
        for item in items:
            try:
                c = Classification.model_validate(item)
            except ValidationError as e:
                logger.warning(
                    "dropping malformed classification %r: %s", item, e.errors()[0]["msg"]
                )
                continue
            results[c.id] = c.model_dump()
    return results


# ---------------------------------------------------------------- output


def is_alertable(r):
    return bool(
        r
        and r["relevant"]
        and r["confidence"] == "high"
        and r["direction"] in ("up", "down")
        and r["symbols"]
    )


def format_alert(entry, r):
    action = "Buy" if r["direction"] == "up" else "Sell"
    when = (
        entry["published"].astimezone(IST).strftime("%d %b %H:%M IST")
        if entry["published"]
        else "n/a"
    )
    return (
        f"📰 News — {entry['title']}\n"
        f"Alert — {action} {', '.join(r['symbols'])} ({r['confidence']} confidence)\n"
        f"Why — {r['reason']}\n"
        f"Time — {when} · {entry['source']}\n"
        f"{entry['link']}"
    )


def send_telegram(cfg, text):
    resp = requests.post(
        f"https://api.telegram.org/bot{cfg['telegram_bot_token']}/sendMessage",
        json={"chat_id": cfg["telegram_chat_id"], "text": text, "disable_web_page_preview": True},
        timeout=20,
    )
    if not resp.ok:
        logger.warning("telegram send failed: %s %s", resp.status_code, resp.text[:200])
    return resp.ok


def append_history(record):
    with HISTORY_PATH.open("a") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- cycle


def run_cycle(client, system_prompt, cfg, universe, do_rss=True):
    seen = load_seen()
    now = datetime.now(UTC)
    now_iso = now.isoformat()

    batches = []
    if FAST_LANE_ENABLED:
        try:
            batches.append(fetch_nse_filings(universe))
        except Exception as exc:
            logger.warning("NSE fast lane failed: %s", exc)
    if do_rss:
        for name, url in FEEDS.items():
            try:
                batches.append(fetch_entries(name, url))
            except Exception as exc:
                logger.warning("feed %s failed: %s", name, exc)

    fresh = []
    for entries in batches:
        for e in entries:
            if e["guid"] in seen:
                continue
            seen[e["guid"]] = now_iso
            # skip stale backlog (also makes first run quiet + cheap)
            if e["published"] and (now - e["published"]) > timedelta(minutes=MAX_AGE_MIN):
                continue
            fresh.append(e)
    save_seen(seen)
    if not fresh:
        log("no new headlines")
        return

    log(f"classifying {len(fresh)} new headlines")
    results = classify(client, system_prompt, fresh)

    alerts = []
    for i, e in enumerate(fresh):
        r = results.get(i)
        record = {
            "ts": now_iso,
            "published": e["published"].isoformat() if e["published"] else None,
            "source": e["source"],
            "title": e["title"],
            "link": e["link"],
            "relevant": r["relevant"] if r else None,
            "symbols": r["symbols"] if r else [],
            "direction": r["direction"] if r else None,
            "confidence": r["confidence"] if r else None,
            "reason": r["reason"] if r else None,
            "alerted": is_alertable(r),
        }
        append_history(record)
        if record["alerted"]:
            alerts.append((e, r))

    log(f"{len(alerts)} alertable / {len(fresh)} classified")
    for e, r in alerts[:MAX_ALERTS_PER_CYCLE]:
        send_telegram(cfg, format_alert(e, r))
    if len(alerts) > MAX_ALERTS_PER_CYCLE:
        send_telegram(
            cfg,
            f"…and {len(alerts) - MAX_ALERTS_PER_CYCLE} more alerts this cycle (see news_history.jsonl)",
        )


def main():
    configure_logging("news-alerts")
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="run one cycle and exit")
    args = ap.parse_args()

    cfg = load_config()
    universe = load_universe()
    uni_set = set(universe)
    system_prompt = build_system_prompt(universe)
    client = anthropic.Anthropic(api_key=cfg["anthropic_api_key"])
    log(
        f"news-alerts up: {len(universe)} universe symbols, {len(FEEDS)} feeds "
        f"+ NSE fast lane every {FAST_POLL_SECONDS}s, model={MODEL}"
    )

    last_rss = 0.0
    while True:
        do_rss = (time.time() - last_rss) >= POLL_SECONDS
        try:
            run_cycle(client, system_prompt, cfg, uni_set, do_rss=do_rss)
            if do_rss:
                last_rss = time.time()
        except Exception as exc:
            logger.exception("cycle failed: %s", exc)
        if args.once:
            break
        time.sleep(FAST_POLL_SECONDS)


if __name__ == "__main__":
    main()
