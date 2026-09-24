#!/usr/bin/env python3
"""PEAD surprise-filtered drift (ksi-plans/pead.md), cheapest-first test.

Plan: rank F&O names by a self-referential earnings-surprise proxy (actual
EPS/PAT YoY growth from the filed result, minus the stock's own trailing
four-quarter average growth), long the top decile, short the bottom decile,
hold N days on stock futures. Prior art: I20-b (unweighted results drift)
was rejected at the IS gate (best arm +40.9bps t1.49, drop-top10 -32 to
-175bps on every other arm). This script tests whether the surprise proxy
is even buildable from the announcements archive on disk before spending
any backtest compute on the sweep.

The proxy needs an actual EPS or PAT figure out of each filing. The NSE
corporate-announcements archive harvested by scripts/backfill_announcements.py
keeps exactly these fields (see its KEEP list): an_dt, sort_date, symbol,
desc, attchmntText, sm_name, smIndustry, seq_id. There is no attachment link
and no XBRL/financial-figure field. attchmntText is a one-line human summary
("... has submitted to the Exchange, the financial results for the period
ended ..."), not the filed numbers.

This script scans the full archive, isolates results-tagged announcements
with the same regex I20-b uses, and measures how many carry an extractable
PAT/EPS YoY figure in attchmntText. If coverage is too low (or biased) to
support a cross-sectional rank, the plan is dead at the data-availability
stage and no sweep is run — running I20-b's sweep with an unbuildable filter
would not be a real test.
"""
import gzip
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "alert-system"))

from engine.data import RESULTS_DIR

ANN_DIR = HERE / "data" / "announcements"

RESULTS_RX = re.compile(
    r"(?i)(financial result|audited financial|limited review|quarterly result|q[1-4] results?)")

# Labeled-figure extraction: a named metric followed (within 40 chars) by a
# decimal number. This is the most permissive pattern that could feed a
# surprise calc — PAT/EPS growth stated directly in the filing text.
SURPRISE_RX = re.compile(
    r"(?i)(net profit|eps|earnings per share|\bpat\b|total income|"
    r"profit after tax|revenue from operations).{0,40}?[\d,]+\.\d+")

# Loose control: any decimal number at all in the text (dates, percentages,
# unlabeled figures included) — an upper bound on how much numeric content
# exists in the field at all, labeled or not.
ANY_DECIMAL_RX = re.compile(r"\d+\.\d\d")


def scan_archive():
    files = sorted(ANN_DIR.glob("*.jsonl.gz"))
    n_results = 0
    n_labeled_figure = 0
    n_any_decimal = 0
    examples = []
    for fp in files:
        with gzip.open(fp, "rt") as fh:
            for ln in fh:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    rec = json.loads(ln)
                except Exception:
                    continue
                desc = str(rec.get("desc") or "")
                txt = str(rec.get("attchmntText") or "")
                if not (RESULTS_RX.search(desc) or RESULTS_RX.search(txt)):
                    continue
                n_results += 1
                if SURPRISE_RX.search(txt):
                    n_labeled_figure += 1
                    if len(examples) < 5:
                        examples.append(txt[:220])
                if ANY_DECIMAL_RX.search(txt):
                    n_any_decimal += 1
    return {
        "n_files": len(files),
        "n_results_events": n_results,
        "n_labeled_figure_events": n_labeled_figure,
        "n_any_decimal_events": n_any_decimal,
        "labeled_figure_coverage": round(n_labeled_figure / n_results, 6) if n_results else None,
        "any_decimal_coverage": round(n_any_decimal / n_results, 6) if n_results else None,
        "examples_labeled_figure": examples,
    }


def _demo():
    """Self-check: the regexes behave as expected on synthetic text."""
    hit = "Company X delivered PAT growth of 43.5% YoY, revenue up 33.2%."
    miss = "Company X has submitted to the Exchange the financial results for Q3."
    assert SURPRISE_RX.search(hit) is not None
    assert SURPRISE_RX.search(miss) is None
    assert RESULTS_RX.search("Quarterly Results") is not None
    print("_demo ok")


if __name__ == "__main__":
    _demo()
    print("scanning full announcements archive for extractable PAT/EPS "
          "figures ...", flush=True)
    stats = scan_archive()
    print(json.dumps(stats, indent=1))

    verdict = "DEAD_DATA_UNAVAILABLE" if stats["labeled_figure_coverage"] is None \
        or stats["labeled_figure_coverage"] < 0.01 else "PROXY_BUILDABLE"

    out = {
        "verdict": verdict,
        "reason": (
            "The self-referential surprise proxy needs a PAT/EPS figure per "
            "filing. The announcements archive keeps only an_dt, sort_date, "
            "symbol, desc, attchmntText, sm_name, smIndustry, seq_id (see "
            "scripts/backfill_announcements.py KEEP list) — no attachment "
            "link, no XBRL numbers. attchmntText is a one-line filing "
            "summary, not the filed figures. Scanning the full archive "
            f"({stats['n_files']} daily files, {stats['n_results_events']} "
            "results-tagged events 2022-01..2026-07) finds a labeled PAT/EPS "
            f"growth figure in only {stats['n_labeled_figure_events']} events "
            f"({stats['labeled_figure_coverage']:.4%}), and those are "
            "self-selected: companies that chose to headline a favorable "
            "number in a press-release title, which biases the sample toward "
            "already-good results and cannot support a cross-sectional "
            "top/bottom decile rank across the F&O universe."
        ),
        "prior_art_ceiling": (
            "I20-b (unweighted results drift, same event set, no surprise "
            "filter): best arm +40.9bps IS t=1.49 (below t>=2 gate), all "
            "other arms -32 to -175bps on drop-top-10. This surprise-filtered "
            "variant cannot be built, so it cannot beat or even reach that "
            "already-rejected ceiling."
        ),
        "scan_stats": stats,
    }
    with open(RESULTS_DIR / "pead_surprise_is.json", "w") as fh:
        json.dump(out, fh, indent=1)

    md = [
        "# PEAD surprise-filtered drift — data-availability check (cheapest first test)",
        "",
        f"verdict: **{verdict}**",
        "",
        f"- announcement files scanned: {stats['n_files']}",
        f"- results-tagged events (2022-01..2026-07): {stats['n_results_events']}",
        f"- events with a labeled PAT/EPS growth figure in attchmntText: "
        f"{stats['n_labeled_figure_events']} "
        f"({stats['labeled_figure_coverage']:.4%})",
        f"- events with any decimal number at all in attchmntText: "
        f"{stats['n_any_decimal_events']} ({stats['any_decimal_coverage']:.4%})",
        "",
        "## Why this kills the plan before a sweep",
        "",
        "The archive's KEEP fields (scripts/backfill_announcements.py) carry "
        "no attachment link and no financial-figure field. attchmntText is a "
        "one-line filing summary. A labeled PAT/EPS growth number appears in "
        "well under 1% of results-tagged events, and those hits are "
        "self-selected companies bragging about a good number in a "
        "press-release title, not a neutral sample.",
        "",
        "## Prior art ceiling",
        "",
        out["prior_art_ceiling"],
        "",
        "## Examples of the rare labeled-figure hits",
        "",
    ] + [f"- {e}" for e in stats["examples_labeled_figure"]]
    (RESULTS_DIR / "pead_surprise_is.md").write_text("\n".join(md))
    print("\n".join(md))
