"""Typed records the engine passes between the simulators, metrics and reports.

Trades stay plain dicts at runtime (metrics.summarize builds a DataFrame from
them), so these TypedDicts change no behavior. They let mypy check that every
simulator emits the fields metrics and reports read.
"""

from typing import NotRequired, TypedDict


class Trade(TypedDict):
    """One closed position, net of costs, in rupees unless noted."""

    symbol: str
    dir: str  # "LONG" | "SHORT"
    entry_time: str
    exit_time: str
    entry_px: float
    exit_px: float
    qty: int
    gross: float
    costs: float
    net: float
    exit_reason: str
    # set by the roundtrip and option simulators
    net_bps: NotRequired[float]
    gross_bps: NotRequired[float]
    days: NotRequired[float]
    # option simulator only
    opt_side: NotRequired[str]
    strike: NotRequired[float]
    pct_prem: NotRequired[float]
    hold_days: NotRequired[int]
    late_exit: NotRequired[bool]
    stuck: NotRequired[bool]


class DataStamp(TypedDict):
    """Provenance written next to every run's report."""

    data_dir: str
    symbols_loaded: int
    symbols_skipped: dict[str, str]
    last_bar: str
    ca_table_sha: str
    flags: dict
    engine: str
