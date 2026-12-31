"""Structured transaction-cost model for the daily backtest account.

The model separates the three A-share cost components so that every fill can
be audited:

* commission: ``notional * commission_bps / 10_000`` with a per-fill minimum
  (``min_commission``), charged on both buys and sells;
* stamp duty: sell side only, at the rate effective on the trade date
  (10bp from 2008-09-19, 5bp from 2023-08-28 by default);
* transfer fee: ``notional * transfer_fee_bps / 10_000`` on both sides.

Each component and the total are rounded to the nearest cent (half up) so the
ledger stays in whole cents and ``commission + stamp_duty + transfer_fee ==
total`` holds exactly.  These rates are explicit engineering assumptions for
synthetic validation, not a claim about any live broker's fee schedule.

The legacy fixed-bps model (``fee = notional * cost_bps / 10_000``) is not
routed through this module: callers keep that path untouched whenever the
``fees`` table is absent or not explicitly enabled.
"""

from __future__ import annotations

import math
import numbers
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

import pandas as pd

from ..errors import InputError

__all__ = [
    "DEFAULT_COMMISSION_BPS",
    "DEFAULT_MIN_COMMISSION",
    "DEFAULT_TRANSFER_FEE_BPS",
    "DEFAULT_STAMP_DUTY_SCHEDULE",
    "FeeSchedule",
    "fee_schedule_enabled",
    "load_fee_schedule",
    "fee_for_fill",
]

DEFAULT_COMMISSION_BPS = 2.5
DEFAULT_MIN_COMMISSION = 5.0
DEFAULT_TRANSFER_FEE_BPS = 0.1
DEFAULT_STAMP_DUTY_SCHEDULE: tuple[dict[str, Any], ...] = (
    {"effective_from": "2008-09-19", "bps": 10.0},
    {"effective_from": "2023-08-28", "bps": 5.0},
)
_CENT = Decimal("0.01")
_BUY = "buy"
_SELL = "sell"


def _parse_bool(value: Any, *, default: bool, name: str) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, numbers.Integral) and int(value) in (0, 1):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in {"true", "1", "yes", "y", "on"}:
            return True
        if text in {"false", "0", "no", "n", "off"}:
            return False
    raise InputError(f"{name} must be a boolean, got {value!r}")


def _non_negative_number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise InputError(f"{name} must be numeric, got {value!r}")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise InputError(f"{name} must be numeric, got {value!r}") from exc
    if not math.isfinite(out):
        raise InputError(f"{name} must be finite, got {value!r}")
    if out < 0:
        raise InputError(f"{name} must be non-negative, got {out!r}")
    return float(out)


def _coerce_date(value: Any, name: str) -> pd.Timestamp:
    """Parse a date-like value into a tz-naive, midnight Asia/Shanghai date."""
    if value is None:
        raise InputError(f"{name} is required")
    if isinstance(value, (bool, numbers.Number)):
        # Plain numbers would be read as nanoseconds since 1970 by pandas.
        raise InputError(f"{name} must be a date-like value, got {value!r}")
    if isinstance(value, str) and not value.strip():
        raise InputError(f"{name} is required")
    try:
        ts = pd.Timestamp(value)
    except Exception as exc:
        raise InputError(f"invalid {name}: {value!r}") from exc
    if pd.isna(ts):
        raise InputError(f"invalid {name}: {value!r}")
    if ts.tzinfo is not None:
        ts = ts.tz_convert("Asia/Shanghai").tz_localize(None)
    return ts.normalize()


def _round_cent(value: float) -> float:
    """Round a non-negative money amount to cents, half up."""
    out = float(Decimal(repr(float(value))).quantize(_CENT, rounding=ROUND_HALF_UP))
    return 0.0 if out == 0 else out


def _normalise_stamp_schedule(raw: Any) -> tuple[tuple[pd.Timestamp, float], ...]:
    """Normalise a stamp-duty override into sorted ``(effective_from, bps)``."""
    if raw is None:
        raw = DEFAULT_STAMP_DUTY_SCHEDULE
    if isinstance(raw, Mapping):
        entries: list[Any] = list(raw.items())
    elif isinstance(raw, (str, bytes)) or not isinstance(raw, Sequence):
        raise InputError(
            "fees.stamp_duty_schedule must be a list of "
            "{'effective_from': date, 'bps': number} entries"
        )
    else:
        entries = list(raw)
    parsed: dict[pd.Timestamp, float] = {}
    for i, item in enumerate(entries):
        if isinstance(item, Mapping):
            if "effective_from" not in item:
                raise InputError(f"fees.stamp_duty_schedule[{i}] needs effective_from")
            if "bps" not in item:
                raise InputError(f"fees.stamp_duty_schedule[{i}] needs bps")
            eff_raw = item["effective_from"]
            bps_raw = item["bps"]
        elif isinstance(item, (tuple, list)) and len(item) == 2:
            eff_raw, bps_raw = item
        else:
            raise InputError(
                f"fees.stamp_duty_schedule[{i}] must be an effective_from/bps pair"
            )
        try:
            eff = _coerce_date(eff_raw, f"fees.stamp_duty_schedule[{i}].effective_from")
        except InputError as exc:
            raise InputError(str(exc)) from exc
        bps = _non_negative_number(bps_raw, f"fees.stamp_duty_schedule[{i}].bps")
        if eff in parsed:
            raise InputError(
                f"fees.stamp_duty_schedule has duplicate effective_from {eff:%Y-%m-%d}"
            )
        parsed[eff] = bps
    return tuple(sorted(parsed.items(), key=lambda kv: kv[0]))


@dataclass(frozen=True)
class FeeSchedule:
    """Date- and side-aware transaction-cost schedule.

    All bps figures are basis points of trade notional.  ``stamp_duty_schedule``
    is a sorted tuple of ``(effective_from, bps)`` pairs; the latest entry not
    after the trade date applies to sells.  An empty schedule means no stamp
    duty on any date.  A sell dated before the earliest entry raises
    :class:`InputError` instead of silently understating the tax; buys do not
    depend on the stamp-duty calendar.
    """

    commission_bps: float = DEFAULT_COMMISSION_BPS
    min_commission: float = DEFAULT_MIN_COMMISSION
    transfer_fee_bps: float = DEFAULT_TRANSFER_FEE_BPS
    stamp_duty_schedule: tuple[tuple[pd.Timestamp, float], ...] = field(
        default_factory=lambda: _normalise_stamp_schedule(None)
    )
    enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(
            self,
            "commission_bps",
            _non_negative_number(self.commission_bps, "fees.commission_bps"),
        )
        object.__setattr__(
            self,
            "min_commission",
            _non_negative_number(self.min_commission, "fees.min_commission"),
        )
        object.__setattr__(
            self,
            "transfer_fee_bps",
            _non_negative_number(self.transfer_fee_bps, "fees.transfer_fee_bps"),
        )
        object.__setattr__(
            self,
            "stamp_duty_schedule",
            _normalise_stamp_schedule(self.stamp_duty_schedule),
        )
        object.__setattr__(
            self, "enabled", _parse_bool(self.enabled, default=True, name="fees.enabled")
        )

    # ------------------------------------------------------------------ rates
    def stamp_duty_bps_for(self, trade_date: Any) -> float:
        """Stamp-duty rate effective on ``trade_date`` (0 if no schedule)."""
        d = _coerce_date(trade_date, "trade_date")
        if not self.stamp_duty_schedule:
            return 0.0
        for eff, bps in reversed(self.stamp_duty_schedule):
            if d >= eff:
                return float(bps)
        earliest = self.stamp_duty_schedule[0][0]
        raise InputError(
            f"no stamp duty rate covers trade_date {d:%Y-%m-%d}; the earliest "
            f"effective_from is {earliest:%Y-%m-%d}. Provide "
            "fees.stamp_duty_schedule covering the backtest period."
        )

    def fee_for_fill(self, side: Any, notional: Any, trade_date: Any) -> dict[str, float]:
        """Return ``commission, stamp_duty, transfer_fee, total`` for one fill."""
        side_norm = str(side).strip().lower() if side is not None else ""
        if side_norm not in (_BUY, _SELL):
            raise InputError(f"side must be 'buy' or 'sell', got {side!r}")
        if isinstance(notional, bool):
            raise InputError(f"notional must be numeric, got {notional!r}")
        try:
            amount = float(notional)
        except (TypeError, ValueError) as exc:
            raise InputError(f"notional must be numeric, got {notional!r}") from exc
        if not math.isfinite(amount):
            raise InputError(f"notional must be finite, got {notional!r}")
        if amount < 0:
            raise InputError(f"notional must be non-negative, got {amount!r}")
        # The date is validated even for zero notional: a missing or malformed
        # trade date is always an input error.
        d = _coerce_date(trade_date, "trade_date")
        if amount <= 0:
            return {"commission": 0.0, "stamp_duty": 0.0, "transfer_fee": 0.0, "total": 0.0}
        raw_commission = amount * self.commission_bps / 10000.0
        commission = _round_cent(max(raw_commission, self.min_commission))
        transfer_fee = _round_cent(amount * self.transfer_fee_bps / 10000.0)
        stamp_duty = 0.0
        if side_norm == _SELL and self.stamp_duty_schedule:
            rate_bps = self.stamp_duty_bps_for(d)
            stamp_duty = _round_cent(amount * rate_bps / 10000.0)
        total = _round_cent(commission + stamp_duty + transfer_fee)
        return {
            "commission": float(commission),
            "stamp_duty": float(stamp_duty),
            "transfer_fee": float(transfer_fee),
            "total": float(total),
        }

    def to_dict(self) -> dict[str, Any]:
        """JSON/TOML-friendly snapshot for ``info`` and audit output."""
        return {
            "enabled": bool(self.enabled),
            "commission_bps": float(self.commission_bps),
            "min_commission": float(self.min_commission),
            "transfer_fee_bps": float(self.transfer_fee_bps),
            "stamp_duty_schedule": [
                {"effective_from": eff.strftime("%Y-%m-%d"), "bps": float(bps)}
                for eff, bps in self.stamp_duty_schedule
            ],
            "rounding": "cent_half_up",
            "commission_side": "buy_and_sell",
            "stamp_duty_side": "sell",
            "transfer_fee_side": "buy_and_sell",
            "min_commission_applies": "both_sides",
        }


def fee_schedule_enabled(config: Any) -> bool:
    """True only for an explicitly enabled structured fee mapping/schedule.

    ``None``, a legacy fixed-bps mapping (no ``enabled`` key),
    ``{"enabled": false}`` and a disabled :class:`FeeSchedule` all return
    False so callers keep the legacy ``cost_bps_each_side`` path.  A full
    config mapping carrying a nested ``fees`` table is accepted as well.
    """
    if isinstance(config, FeeSchedule):
        return bool(config.enabled)
    if isinstance(config, Mapping):
        if "enabled" not in config and "fees" in config:
            return fee_schedule_enabled(config["fees"])
        return _parse_bool(config.get("enabled"), default=False, name="fees.enabled")
    return False


def load_fee_schedule(config: Any) -> FeeSchedule:
    """Build a :class:`FeeSchedule` from a ``[fees]`` table or full config.

    Missing rate keys fall back to the documented defaults (2.5bp commission,
    CNY 5 minimum commission, 0.1bp transfer fee, default stamp-duty history).
    ``enabled`` defaults to True for a standalone schedule; routing between
    the structured and legacy models is the caller's decision (see
    :func:`fee_schedule_enabled`).
    """
    if isinstance(config, FeeSchedule):
        return config
    if config is None:
        raise InputError("fees config is missing")
    if not isinstance(config, Mapping):
        raise InputError(
            f"fees config must be a mapping, got {type(config).__name__}"
        )
    table: Mapping[str, Any] = config
    if "fees" in config and isinstance(config["fees"], (Mapping, FeeSchedule)):
        nested = config["fees"]
        if isinstance(nested, FeeSchedule):
            return nested
        table = nested
    commission = table.get("commission_bps", DEFAULT_COMMISSION_BPS)
    minimum = table.get("min_commission", DEFAULT_MIN_COMMISSION)
    transfer = table.get("transfer_fee_bps", DEFAULT_TRANSFER_FEE_BPS)
    stamp = table.get("stamp_duty_schedule", None)
    return FeeSchedule(
        commission_bps=DEFAULT_COMMISSION_BPS if commission is None else commission,
        min_commission=DEFAULT_MIN_COMMISSION if minimum is None else minimum,
        transfer_fee_bps=DEFAULT_TRANSFER_FEE_BPS if transfer is None else transfer,
        stamp_duty_schedule=_normalise_stamp_schedule(stamp),
        enabled=_parse_bool(table.get("enabled"), default=True, name="fees.enabled"),
    )


_DEFAULT_SCHEDULE = FeeSchedule()


def fee_for_fill(
    side: Any,
    notional: Any,
    trade_date: Any,
    schedule: FeeSchedule | Mapping[str, Any] | None = None,
) -> dict[str, float]:
    """Fee components for one fill under ``schedule`` (default A-share table).

    ``schedule`` may be a :class:`FeeSchedule`, a fees mapping, or None for
    the defaults defined in this module.
    """
    if schedule is None:
        table = _DEFAULT_SCHEDULE
    elif isinstance(schedule, FeeSchedule):
        table = schedule
    elif isinstance(schedule, Mapping):
        table = load_fee_schedule(schedule)
    else:
        raise InputError(
            f"schedule must be a FeeSchedule or mapping, got {type(schedule).__name__}"
        )
    return table.fee_for_fill(side, notional, trade_date)
