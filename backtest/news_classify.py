#!/usr/bin/env python3
"""Classify NSE corporate filings with Gemini 2.5 Flash (event class, direction, materiality).

Input:  backtest/data/announcements/{YYYYMMDD}.jsonl.gz  (backfill_announcements.py)
Output: backtest/results/news_classified.jsonl.gz  (committed — one line per filing:
        seq_id, symbol, an_dt, desc, event_class, direction, materiality)

Deterministic pre-filter first (universe symbols + boilerplate category drop),
then batched LLM calls. Resumable: already-classified seq_ids are skipped.

Usage:
    GEMINI_API_KEY=... python3.11 news_classify.py [--smoke] [--stats]
"""

import argparse
import gzip
import json
import os
import re
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

BASE = Path(__file__).resolve().parent
ANN_DIR = BASE / "data" / "announcements"
OUT_PATH = BASE / "results" / "news_classified.jsonl.gz"

MODEL = "gemini-2.5-flash"
URL = f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent"
# VERTEX_PROJECT set -> Vertex AI endpoint with gcloud OAuth (bills GCP credits, no API key)
VERTEX_PROJECT = os.environ.get("VERTEX_PROJECT")
VERTEX_URL = (f"https://aiplatform.googleapis.com/v1/projects/{VERTEX_PROJECT}"
              f"/locations/global/publishers/google/models/{MODEL}:generateContent")
BATCH = 40
WORKERS = 6
TEXT_CAP = 400  # chars of attchmntText per filing

# categories that are never price-moving (or are reactive/lookahead traps)
DROP_EXACT = {
    # boilerplate compliance
    "Loss of share certificate", "Loss of Share Certificates",
    "Duplicate share certificate", "Issue of Duplicate Share Certificate",
    "Certificate under SEBI (Depositories and Participants) Regulations, 2018",
    "Closure of trading window", "Trading Window", "Trading Window-XBRL",
    "Newspaper Advertisements", "Copy of Newspaper Publication",
    "Annual General Meeting", "Shareholders meeting", "Postal Ballot",
    "Notice Of Shareholders Meetings-XBRL", "Record Date", "Book Closure",
    "Related Party Transaction", "ESOP/ESPS/SBEB Scheme", "ESOP/ESOS/ESPS",
    "Allotment of ESOP / ESPS", "Change in Company Secretary/Compliance Officer",
    "Registrar and Share Transfer Agent",
    "Communication to shareholders as per Reg 30", "Integrated Filing- Governance",
    "Disclosure under SEBI Takeover Regulations",
    "Disclosure under SEBI Takeovers Regulations",
    # scheduling / redundant re-publications (info already out elsewhere)
    "Schedule of Analysts/Institutional Investor Meet/Con. Call",
    "Recording of Analysts/Institutional Investor Meet/Con. Call",
    "Transcript of Analysts/Institutional Investor Meet/Con. Call",
    "Analysts/Institutional Investor Meet/Con. Call Updates",
    "Board Meeting Intimation", "Notice of Board Meeting", "Investor Presentation",
    "Daily Buy Back of securities",  # daily execution reports; the buyback launch files separately
    # reactive to a price move already underway — conditioning on these is lookahead
    "Price movement", "Spurt in Volume", "News Verification", "Clarification",
}
DROP_SUBSTR = [
    "Regulation 74 (5)", "Reg. 74 (5)", "XBRL", "Compliance Certificate",
    "Newspaper", "Investor Grievance", "Statement Of Deviation",
    "Trading Plan", "Reconciliation of Share Capital",
]

EVENT_CLASSES = [
    "earnings", "guidance", "order_win", "ma_stake_jv", "capex_expansion",
    "fundraise_dilution", "rating_action", "regulatory_action", "regulatory_approval",
    "pledge_encumbrance", "insider_block_deal", "mgmt_change", "dividend_buyback",
    "default_distress", "operational_update", "other", "boilerplate",
]

SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "items": {
            "type": "ARRAY",
            "items": {
                "type": "OBJECT",
                "properties": {
                    "id": {"type": "INTEGER"},
                    "event_class": {"type": "STRING", "enum": EVENT_CLASSES},
                    "direction": {"type": "STRING", "enum": ["up", "down", "neutral", "unclear"]},
                    "materiality": {"type": "STRING", "enum": ["high", "medium", "low"]},
                },
                "required": ["id", "event_class", "direction", "materiality"],
            },
        }
    },
    "required": ["items"],
}

SYSTEM = """You classify Indian NSE corporate filings for a trader. For each filing (symbol, category, text) return:
- event_class: the best-fitting class. "earnings" = actual result numbers; "operational_update" = monthly sales/production/business updates; "boilerplate" = routine compliance with no price relevance.
- direction: expected NEAR-TERM price impact on that stock ("up"/"down"), "neutral" if none, "unclear" if genuinely ambiguous. Examples: order win / rating upgrade / strong results = up; penalty / default / pledge increase / weak results / dilutive fundraise = down.
- materiality: "high" only if clearly price-moving for that company (large relative to its size, unexpected, or binding). Routine/small = low.
Return one item per input id."""


def log(m):
    print(m, flush=True)


def load_universe():
    return {p.name.split(".")[0] for p in (BASE / "data" / "1m").glob("*.csv.gz")}


def keep(row, universe):
    if row.get("symbol") not in universe:
        return False
    desc = row.get("desc") or ""
    if desc in DROP_EXACT:
        return False
    return not any(s in desc for s in DROP_SUBSTR)


def load_rows(universe):
    rows = []
    for fp in sorted(ANN_DIR.glob("*.jsonl.gz")):
        with gzip.open(fp, "rt") as f:
            for line in f:
                r = json.loads(line)
                if keep(r, universe):
                    rows.append(r)
    return rows


def load_done():
    done = set()
    if OUT_PATH.exists():
        with gzip.open(OUT_PATH, "rt") as f:
            for line in f:
                done.add(json.loads(line)["seq_id"])
    return done


_token = {"val": None, "ts": 0.0}


def gcloud_token(force=False):
    # ponytail: 45-min cache; OAuth tokens live ~60 min
    if force or time.time() - _token["ts"] > 2700:
        _token["val"] = subprocess.check_output(
            ["gcloud", "auth", "print-access-token"], text=True).strip()
        _token["ts"] = time.time()
    return _token["val"]


def gemini_classify(api_key, batch):
    """batch: list of (row, local_id). Returns {local_id: result} for one API call."""
    payload_items = [
        {"id": i, "symbol": r["symbol"], "category": r.get("desc") or "",
         "text": (r.get("attchmntText") or "")[:TEXT_CAP]}
        for r, i in batch
    ]
    body = {
        "system_instruction": {"parts": [{"text": SYSTEM}]},
        "contents": [{"role": "user", "parts": [{"text": json.dumps(payload_items, ensure_ascii=False)}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": SCHEMA,
            "thinkingConfig": {"thinkingBudget": 0},
            "maxOutputTokens": 8192,
        },
    }
    for attempt in range(5):
        if VERTEX_PROJECT:
            resp = requests.post(VERTEX_URL, json=body, timeout=120,
                                 headers={"Authorization": f"Bearer {gcloud_token()}"})
        else:
            resp = requests.post(URL, params={"key": api_key}, json=body, timeout=120)
        if resp.status_code == 200:
            data = resp.json()
            text = data["candidates"][0]["content"]["parts"][0]["text"]
            return {it["id"]: it for it in json.loads(text)["items"]}
        if resp.status_code == 401 and VERTEX_PROJECT:
            gcloud_token(force=True)
            continue
        if resp.status_code in (429, 500, 503):
            wait = min(60, 2 ** attempt * 5)
            log(f"  gemini {resp.status_code}, retry in {wait}s")
            time.sleep(wait)
            continue
        raise RuntimeError(f"gemini {resp.status_code}: {resp.text[:300]}")
    raise RuntimeError("gemini: retries exhausted")


def rules_classify(r):
    """Deterministic (category + keyword) fallback — no LLM. Conservative:
    direction 'unclear' whenever the category alone can't sign it."""
    desc = (r.get("desc") or "")
    text = ((r.get("attchmntText") or "") + " " + desc).lower()

    def has(*words):
        return any(w in text for w in words)

    d = desc.lower()
    if "credit rating" in d or "rating" == d:
        if has("upgrad"):
            return "rating_action", "up", "high"
        if has("downgrad", "watch negative", "outlook revised to negative"):
            return "rating_action", "down", "high"
        return "rating_action", "unclear", "medium"
    if has("bagging", "receiving of order", "awarding of order", "award of order", "receipt of order",
           "secures order", "wins order", "order worth", "contract worth", "letter of award",
           "letter of intent", "work order", "supply order", "bags order", "order win",
           "new order", "orders aggregating", "contract for supply"):
        return "order_win", "up", "high"
    if "default" in d or has("insolvency", "nclt admission", "cirp"):
        return "default_distress", "down", "high"
    if "action(s) initiated or orders passed" in d or has("show cause", "penalty imposed", "seizure", "search operation", "raid"):
        return "regulatory_action", "down", "medium"
    if has("usfda", "establishment inspection", "final approval", "anda approval", "who-gmp") \
            or re.search(r"\beir\b", text):  # whole word, so "their" and "Weir" never match
        return "regulatory_approval", "up", "medium"
    if d in ("acquisition", "amalgamation/merger", "joint venture", "scheme of arrangement") or has("slump sale", "divestment", "stake sale"):
        return "ma_stake_jv", "unclear", "medium"
    if d in ("dividend", "buy back", "buyback", "bonus issue", "stock split") or has("buyback of equity"):
        return "dividend_buyback", "up", "low"
    if d in ("financial result updates", "outcome of board meeting") or has("unaudited financial results", "audited financial results"):
        return "earnings", "unclear", "high"
    if d in ("resignation", "cessation"):
        mat = "high" if has("managing director", "chief executive", "chief financial", " ceo", " cfo", " md ") else "low"
        return "mgmt_change", "down" if mat == "high" else "neutral", mat
    if d in ("appointment", "re-appointment", "change in directorate"):
        return "mgmt_change", "neutral", "low"
    if has("qip", "preferential issue", "preferential allotment", "rights issue", "fund raising", "raising of funds"):
        return "fundraise_dilution", "unclear", "medium"
    if has("pledge", "encumbrance"):
        return "pledge_encumbrance", "down", "medium"
    if has("capacity expansion", "commercial production", "commissioning of", "new plant", "capex"):
        return "capex_expansion", "up", "medium"
    if has("monthly business update", "production volume", "sales volume", "total sales of", "auto sales"):
        return "operational_update", "unclear", "medium"
    if d in ("press release", "general updates", "updates", "disclosure of other upsi/material event"):
        return "other", "unclear", "low"
    return "boilerplate", "neutral", "low"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--smoke", action="store_true", help="classify one batch and print")
    ap.add_argument("--stats", action="store_true", help="print filter stats and exit")
    ap.add_argument("--rules", action="store_true", help="deterministic classification, no LLM")
    args = ap.parse_args()

    universe = load_universe()
    rows = load_rows(universe)
    log(f"after universe+category filter: {len(rows)} filings")
    if args.stats:
        for desc, n in Counter(r["desc"] for r in rows).most_common(30):
            log(f"  {n:6d}  {desc}")
        return

    if args.rules:
        out_path = OUT_PATH.with_name("news_classified_rules.jsonl.gz")
        with gzip.open(out_path, "wt") as out:
            counts = Counter()
            for r in rows:
                ec, direction, mat = rules_classify(r)
                counts[(ec, direction)] += 1
                out.write(json.dumps({
                    "seq_id": r["seq_id"], "symbol": r["symbol"], "an_dt": r["an_dt"],
                    "desc": r.get("desc"), "event_class": ec, "direction": direction,
                    "materiality": mat, "classifier": "rules",
                }, ensure_ascii=False) + "\n")
        log(f"rules mode: {len(rows)} -> {out_path}")
        for (ec, direction), n in counts.most_common(25):
            log(f"  {n:6d}  {ec:20s} {direction}")
        return

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key and not VERTEX_PROJECT:
        sys.exit("set GEMINI_API_KEY or VERTEX_PROJECT")
    done = load_done()
    todo = [r for r in rows if r["seq_id"] not in done]
    log(f"already classified: {len(done)}, todo: {len(todo)}")
    if args.smoke:
        todo = todo[:BATCH]

    batches = [[(r, j) for j, r in enumerate(todo[i:i + BATCH])]
               for i in range(0, len(todo), BATCH)]

    written = 0
    t0 = time.time()
    with gzip.open(OUT_PATH, "at") as out:
        with ThreadPoolExecutor(max_workers=WORKERS) as ex:
            for batch, results in zip(batches, ex.map(lambda b: gemini_classify(api_key, b), batches)):
                for r, local_id in batch:
                    res = results.get(local_id)
                    rec = {
                        "seq_id": r["seq_id"], "symbol": r["symbol"], "an_dt": r["an_dt"],
                        "desc": r.get("desc"),
                        "event_class": res["event_class"] if res else "other",
                        "direction": res["direction"] if res else "unclear",
                        "materiality": res["materiality"] if res else "low",
                        "llm_missing": res is None,
                    }
                    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    written += 1
                    if args.smoke:
                        log(f"  {r['symbol']:12s} {rec['event_class']:18s} {rec['direction']:8s} "
                            f"{rec['materiality']:6s} | {(r.get('attchmntText') or '')[:70]}")
                if written % 2000 < BATCH:
                    rate = written / max(1, time.time() - t0)
                    log(f"{written}/{len(todo)} done ({rate:.0f}/s, eta {(len(todo)-written)/max(rate,0.1)/60:.0f} min)")
    log(f"DONE: {written} classified this run -> {OUT_PATH}")


if __name__ == "__main__":
    main()
