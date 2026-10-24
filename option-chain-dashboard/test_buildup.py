"""Buildup classification (mirror of index.html buildup()) + sample.json shape.

Run from the repo root: `uv run pytest option-chain-dashboard`
"""

import json
from pathlib import Path


def buildup(chg_ltp, chg_oi):
    if chg_ltp > 0 and chg_oi > 0:
        return "Long Buildup"
    if chg_ltp < 0 and chg_oi > 0:
        return "Short Buildup"
    if chg_ltp < 0 and chg_oi < 0:
        return "Long Unwinding"
    if chg_ltp > 0 and chg_oi < 0:
        return "Short Covering"
    return ""


def test_buildup_quadrants_and_sample_shape():
    # Canonical 4 quadrants (must match index.html buildup()).
    assert buildup(1, 1) == "Long Buildup"
    assert buildup(-1, 1) == "Short Buildup"
    assert buildup(-1, -1) == "Long Unwinding"
    assert buildup(1, -1) == "Short Covering"
    assert buildup(0, 5) == ""  # no price move -> unclassified

    s = json.loads((Path(__file__).parent / "sample.json").read_text())
    r = s["records"]
    assert r["underlyingValue"] and r["expiryDates"] and r["data"]
    row = r["data"][0]
    for leg in ("CE", "PE"):
        for k in (
            "openInterest",
            "changeinOpenInterest",
            "totalTradedVolume",
            "lastPrice",
            "change",
        ):
            assert k in row[leg], f"{leg}.{k} missing"
    print("ok")


if __name__ == "__main__":
    test_buildup_quadrants_and_sample_shape()
