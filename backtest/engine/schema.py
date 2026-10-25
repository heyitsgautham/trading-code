"""Typed schema for engine configs (the YAML files under strategies/).

runner.load_config() merges a YAML file onto runner.DEFAULTS and validates the
result here before anything runs, so a typo such as `exit: {type: eodd}` or
`side: longg` fails at load time with the field named, instead of deep inside
a multi-hour run.

Validation only: load_config() still returns the merged plain dict. The
config hash, the registry and every reader keep working on that dict, so
registered run hashes do not change.
"""

from datetime import date
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .costs import ROUTES

DateLike = str | date

EXIT_TYPES = ("eod", "flip", "sl_tp", "trail", "next_open", "flip_close", "prem_sl_tp")


class _Section(BaseModel):
    # Unknown keys are tolerated: research configs carry notes and one-off
    # flags the engine ignores, and rejecting them would break old configs.
    model_config = ConfigDict(extra="allow")


class DataFlags(_Section):
    ca_adjust: bool = True
    muhurat_filter: bool = True
    cache: bool = True


class Warmup(_Section):
    days: int | None = Field(default=None, ge=0)
    bars: int | None = Field(default=None, ge=0)


class Entry(_Section):
    window: tuple[str, str] | None = None
    max_per_day: int = Field(default=0, ge=0)
    squareoff: str = "15:15"
    require_same_day_entry: bool = False

    @field_validator("squareoff")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        h, _, m = v.partition(":")
        if not (h.isdigit() and m.isdigit() and 0 <= int(h) < 24 and 0 <= int(m) < 60):
            raise ValueError(f"squareoff must be HH:MM, got {v!r}")
        return v


class Exit(_Section):
    type: Literal[EXIT_TYPES]  # type: ignore[valid-type]
    sl: float | None = Field(default=None, gt=0)
    tp: float | None = Field(default=None, gt=0)
    trail: float | None = Field(default=None, gt=0)


class Costs(_Section):
    route: str

    @field_validator("route")
    @classmethod
    def _known(cls, v: str) -> str:
        if v not in ROUTES:
            raise ValueError(f"unknown cost route {v!r} (have {sorted(ROUTES)})")
        return v


class Window(_Section):
    is_: tuple[DateLike, DateLike] = Field(alias="is")
    oos: tuple[DateLike, DateLike]


class Instrument(_Section):
    type: Literal["option"]
    flag: Literal["MONTH", "WEEK"] = "MONTH"
    side: Literal["CALL", "PUT"] = "CALL"
    min_premium: float = Field(default=0.5, ge=0)


class EngineConfig(_Section):
    name: str = Field(min_length=1)
    signal: str
    universe: str | list[str]
    timeframe: int = Field(gt=0)
    session_filter: bool
    data: DataFlags
    signal_params: dict[str, Any]
    warmup: Warmup | None
    min_bars: int = Field(ge=0)
    side: Literal["long", "short", "both"]
    allow_short: bool
    entry: Entry
    exit: Exit
    costs: Costs
    slippage_bp: float = Field(ge=0)
    qty_from_slipped: bool
    notional: float = Field(gt=0)
    window: Window
    date_from: DateLike | None
    date_to: DateLike | None
    purpose: Literal["research", "tune"]
    instrument: Instrument | None = None

    @field_validator("signal")
    @classmethod
    def _signal_ref(cls, v: str) -> str:
        path, sep, fn = v.partition("::")
        if not (sep and path.endswith(".py") and fn.isidentifier()):
            raise ValueError(f"signal must look like signals/file.py::function, got {v!r}")
        return v


def _problems(e: ValidationError) -> str:
    return "; ".join(f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in e.errors())


def validate_config(cfg: dict) -> EngineConfig:
    """Validate a merged config; raise ValueError naming every bad field."""
    try:
        return EngineConfig.model_validate(cfg)
    except ValidationError as e:
        raise ValueError(f"invalid config {cfg.get('name', '?')!r}: {_problems(e)}") from None


class WalkForwardConfig(_Section):
    """A walk-forward YAML: a base engine config plus a parameter grid."""

    name: str = Field(min_length=1)
    base: str
    grid: dict[str, list[Any]] = Field(min_length=1)
    train_months: int = Field(gt=0)
    test_months: int = Field(gt=0)
    metric: Literal["avg_net_bps", "total_net", "profit_factor"] = "avg_net_bps"
    min_trades_per_window: int = Field(default=30, ge=0)

    @field_validator("grid")
    @classmethod
    def _non_empty_axes(cls, v: dict[str, list[Any]]) -> dict[str, list[Any]]:
        empty = [k for k, vals in v.items() if not vals]
        if empty:
            raise ValueError(f"grid axes with no values: {empty}")
        return v


def validate_wf_config(wf: dict) -> WalkForwardConfig:
    """Validate a walk-forward YAML; raise ValueError naming every bad field."""
    try:
        return WalkForwardConfig.model_validate(wf)
    except ValidationError as e:
        name = wf.get("name", "?")
        raise ValueError(f"invalid walk-forward config {name!r}: {_problems(e)}") from None
