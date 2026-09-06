"""I22-c random-entry NULL (PREREG-I22 §4b diagnostics — non-gating).

Same eligible slots as i22c_expiry_momentum (index-option expiry days for the
configured sym+cycle, 15m closed bars in 12:30–14:00 IST) but entries are
deterministic seeded pseudo-random draws: a slot fires with probability
`fire_frac` (~15%), drawn from numpy default_rng(seed=7). Identical exits
come from the YAML (prem_sl_tp + squareoff), not here.
params: expiry_csv, sym, cycle, seed=7, fire_frac=0.15
"""
import os
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from i22c_expiry_momentum import _expiry_dates  # noqa: E402


def entries(df, params):
    seed = int(params.get("seed", 7))
    frac = float(params.get("fire_frac", 0.15))
    expiry_days = _expiry_dates(params)

    date = df["datetime"].dt.date
    tod = df["datetime"].dt.strftime("%H:%M")
    on_day = date.isin(expiry_days)
    window = (tod >= "12:30") & (tod < "14:00")

    rng = np.random.default_rng(seed)
    u = rng.random(len(df))
    fire = (on_day & window & (u < frac)).to_numpy()

    esig = np.zeros(len(df), dtype=int)
    esig[fire] = 1
    return {"esig": esig, "sig": esig.copy()}
