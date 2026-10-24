# news-alerts — RSS → LLM classification → Telegram

Capture-first news system (paper/monitor phase). Polls Indian market RSS feeds,
classifies every new headline with Claude Haiku (relevant? which F&O
symbols? direction? confidence?), appends **everything** to
`news_history.jsonl` (flywheel — append-only, committed), and pushes only
high-confidence directional items to Telegram.

**Alerts are context, not trade triggers — now BACKTESTED, not assumed.**
The 4.5-year filings drift study (RESEARCH-LOG §7 + 7b, LLM-labelled) found:
entry latency is irrelevant (drift flat from 1m to 60m post-filing), intraday
news-chasing is net-negative, and the overnight news-drift edge persists OOS
(+14.7bps net, t 3.4) **but only in the illiquid tail** — on the tradeable
liquid-50 it is −3.0bps (t −0.5). **Not tradeable at retail-executable size —
do not trade these alerts.** Use: veto/context, results-calendar awareness,
and flywheel capture to detect if the edge migrates into liquid names.

## Sources (verified 2026-07-10)

- **NSE filings fast lane** — polls the exchange corporate-announcements API
  directly (curl_cffi) every `NEWS_FAST_POLL_SECONDS` (90s). This is the
  origin of stock news; RSS articles are written from these, 5–30 min later.
  Noise categories filtered before classification (`FAST_LANE_NOISE`).
- **RSS slow lane** — Moneycontrol (buzzing/business/economy/markets),
  ET Markets, Livemint markets, Investing.com; every `NEWS_POLL_SECONDS`
  (600s). Business Standard blocks scripted fetches (403) — excluded.
- **Events calendar** (`calendar_events.py`) — upcoming universe results/board
  meetings (NSE event-calendar API) + macro dates (`macro_events.json`,
  hand-maintained). `--digest` sends today+tomorrow to Telegram; cron it
  weekday mornings. `upcoming()` is the machine-readable veto feed.

## Setup

```bash
uv sync                              # from the repo root
cp config.example.json config.json   # gitignored — fill in:
```

- `anthropic_api_key` — console.anthropic.com → API keys.
- `telegram_bot_token` — Telegram → @BotFather → `/newbot`.
- `telegram_chat_id` — message your new bot once, then
  `curl https://api.telegram.org/bot<TOKEN>/getUpdates` → `chat.id`.

## Run

```bash
python3.11 news_alert.py --once   # one cycle (testing)
python3.11 news_alert.py          # loop, every NEWS_POLL_SECONDS (600)
uv run pytest news-alerts         # from the repo root, no network or key needed
```

Env knobs: `NEWS_POLL_SECONDS` (600), `NEWS_MAX_AGE_MIN` (120 — headlines older
than this are marked seen but not classified/alerted), `NEWS_MODEL`
(`claude-haiku-4-5`).

## Cost

~100–300 headlines/day × ~1.5K input tokens/batch-share on Haiku
($1/$5 per MTok) ≈ well under $0.50/day.

## Files

- `news_alert.py` — the whole system (fetch → dedupe → classify → alert → log).
- `news_history.jsonl` — flywheel: one JSON line per classified headline
  (`ts`, `published`, `source`, `title`, `symbols`, `direction`, `confidence`,
  `reason`, `alerted`). Commit regularly from the capture machine; never rewrite.
- `seen_state.json` — machine-local dedupe state (gitignored, 3-day retention).
- `config.json` — secrets (gitignored).

## Alert format

```
📰 News — <headline>
Alert — Buy|Sell <SYMBOLS> (high confidence)
Why — <one-line reason>
Time — 09 Jul 14:32 IST · MC-buzzing
<link>
```

## Historical validation (built — backtest/)

The drift question ("does filing news still move price at retail latency?")
is answered empirically, not assumed:

- `backtest/scripts/backfill_announcements.py` — NSE filings archive 2022→,
  second-precision timestamps (gitignored bulk, re-derivable).
- `backtest/news_classify.py` — event-class/direction/materiality labels.
  `--rules` = deterministic category+keyword classifier (no LLM);
  LLM mode: Gemini 2.5 Flash, `VERTEX_PROJECT=<gcp-project>` (Vertex OAuth)
  or `GEMINI_API_KEY`. Full 59.5k pass done 2026-07-11 (~$8).
- `backtest/news_drift_bt.py` — joins events to the 1m archive: entry-lag decay
  curve, horizons +30m→+3d, net of costs, IS/OOS, liquid-50. Verdict in
  `backtest/results/news_drift_report.json` and RESEARCH-LOG.

## Later (not built — on purpose)

- Veto/context feed into the :9000 orchestrator once it exists
  (`calendar_events.upcoming()` is ready as the events side of that).
