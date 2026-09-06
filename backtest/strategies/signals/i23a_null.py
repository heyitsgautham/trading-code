"""I23-a random-entry NULL (PREREG-I23 §4 diagnostics — non-gating).

Same eligible slots as i23a_expiry_momentum (stock-option monthly expiry
days, 15m closed bars in 12:30–14:00 IST) but entries are deterministic
seeded pseudo-random draws: a slot fires with probability `fire_frac`
(~15%), drawn from numpy default_rng(seed=7). Identical exits come from the
YAML (prem_sl_tp + squareoff), not here. invert_day_filter supported for
parity with the momentum signal.

params: expiry_csv, seed=7, fire_frac=0.15, invert_day_filter (bool)
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from i23a_expiry_momentum import _expiry_dates  # noqa: E402


def entries(df, params):
    seed = int(params.get("seed", 7))
    frac = float(params.get("fire_frac", 0.15))
    invert = bool(params.get("invert_day_filter", False))
    expiry_days = _expiry_dates(params)

    date = df["datetime"].dt.date
    tod = df["datetime"].dt.strftime("%H:%M")
    on_day = date.isin(expiry_days)
    if invert:
        on_day = ~on_day
    window = (tod >= "12:30") & (tod < "14:00")

    rng = np.random.default_rng(seed)
    u = rng.random(len(df))
    fire = (on_day & window & (u < frac)).to_numpy()

    esig = np.zeros(len(df), dtype=int)
    esig[fire] = 1
    return {"esig": esig, "sig": esig.copy()}
