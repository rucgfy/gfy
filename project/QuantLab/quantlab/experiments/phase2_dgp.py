"""Phase-2 synthetic data-generating processes built on the frozen sim42 engine.

Everything here is synthetic engineering calibration.  The null scenario is the
frozen ``sim42`` generator with only the data seed changed.  The linear and
nonlinear scenarios inject a monthly expected-return drift that is known at the
signal close: features are recomputed sequentially from the current path, then
a constant daily drift is added over the next holding period.  No future price
information is used to form a signal, and the drift is applied to every future
row only after the signal date.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..data.calendar import build_schedule
from ..data.fixture import _build_tables
from ..data.validate import validate_tables
from ..errors import InputError

__all__ = [
    "SIGNAL_FACTORS",
    "build_market",
    "apply_vol_regime",
    "inject_signal",
    "linear_strength_grid",
    "nonlinear_strength_grid",
]

SIGNAL_FACTORS: tuple[str, ...] = (
    "MOM20", "MOM60", "MOM120", "REV5", "VOL20", "VOL60", "TURN20", "TURN60"
)
LINEAR_GRID: tuple[float, ...] = (0.02, 0.03, 0.04, 0.05)
NONLINEAR_GRID: tuple[float, ...] = (0.02, 0.03, 0.04, 0.05)


def linear_strength_grid() -> tuple[float, ...]:
    return LINEAR_GRID


def nonlinear_strength_grid() -> tuple[float, ...]:
    return NONLINEAR_GRID


def _zscore(x: np.ndarray) -> np.ndarray:
    x = np.asarray(x, dtype=float)
    sd = float(np.nanstd(x, ddof=1)) if np.isfinite(x).sum() > 1 else 0.0
    if not np.isfinite(sd) or sd <= 1e-12:
        return np.zeros_like(x)
    z = (x - float(np.nanmean(x))) / sd
    return np.clip(z, -3.0, 3.0)


def _pct(raw: np.ndarray) -> np.ndarray:
    return pd.Series(raw, dtype="float64").rank(method="average", pct=True).to_numpy(dtype=float)


def _signal_score(log_c: np.ndarray, turnover: np.ndarray, si: int, signs: list[int], scenario: str) -> np.ndarray:
    """Cross-sectional score at signal index ``si`` using only closes up to ``si``."""

    if si < 121:
        return np.zeros(log_c.shape[1], dtype=float)
    p = np.exp(np.asarray(log_c[si - 120 : si + 1], dtype=float))
    last = p[-1]
    raw = {
        "MOM20": last / p[-21] - 1.0,
        "MOM60": last / p[-61] - 1.0,
        "MOM120": last / p[-121] - 1.0,
        "REV5": 1.0 - last / p[-6],
    }
    r = p[1:] / p[:-1] - 1.0
    raw["VOL20"] = np.std(r[-20:], axis=0, ddof=1)
    raw["VOL60"] = np.std(r[-60:], axis=0, ddof=1)
    raw["TURN20"] = np.mean(turnover[si - 19 : si + 1], axis=0)
    raw["TURN60"] = np.mean(turnover[si - 59 : si + 1], axis=0)
    pcts = {name: _pct(raw[name] * float(sign)) for name, sign in zip(SIGNAL_FACTORS, signs)}
    if scenario == "linear":
        composite = np.mean([pcts[name] for name in SIGNAL_FACTORS], axis=0)
        return _zscore(composite)
    if scenario == "nonlinear":
        mom = np.mean([pcts[name] for name in ("MOM20", "MOM60", "MOM120")], axis=0)
        low_vol = np.mean([pcts[name] for name in ("VOL20", "VOL60")], axis=0)
        return _zscore(_zscore(mom) * _zscore(low_vol))
    raise InputError(f"unknown signal scenario: {scenario!r}")


def _frames_arrays(tables: Mapping[str, pd.DataFrame], symbols: list[str], dates: pd.DatetimeIndex):
    """Return open/close/turnover matrices in [date, symbol] order."""

    b = tables["bars"]
    close = b.pivot(index="date", columns="symbol", values="close").reindex(index=dates, columns=symbols)
    open_ = b.pivot(index="date", columns="symbol", values="open").reindex(index=dates, columns=symbols)
    turn = b.pivot(index="date", columns="symbol", values="turnover").reindex(index=dates, columns=symbols)
    return (
        open_.to_numpy(dtype=float),
        close.to_numpy(dtype=float),
        turn.to_numpy(dtype=float),
    )


def _rebuild_from_prices(
    tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    open_px: np.ndarray,
    close_px: np.ndarray,
) -> dict[str, pd.DataFrame]:
    """Write new raw prices and recompute limit rules / market caps coherently."""

    dates = pd.DatetimeIndex(tables["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    open_px = np.maximum(np.round(np.asarray(open_px, dtype=float), 2), 0.01)
    close_px = np.maximum(np.round(np.asarray(close_px, dtype=float), 2), 0.01)
    out = {name: df.copy() for name, df in tables.items()}
    bars = out["bars"]
    date_pos = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    sym_pos = {s: j for j, s in enumerate(symbols)}
    ii = bars["date"].map(date_pos).to_numpy(dtype=int)
    jj = bars["symbol"].map(sym_pos).to_numpy(dtype=int)
    bars["open"] = open_px[ii, jj]
    bars["close"] = close_px[ii, jj]
    bars["adj_open"] = bars["open"]
    bars["adj_close"] = bars["close"]

    rules = out["security_rules"]
    base_limit_up = rules["limit_up"].to_numpy(dtype=float).copy()
    base_limit_down = rules["limit_down"].to_numpy(dtype=float).copy()
    prev_close = np.vstack([close_px[0:1], close_px[:-1]])
    limit_up = np.round(prev_close * 1.10, 2)
    limit_down = np.round(prev_close * 0.90, 2)
    # Day 0 has no previous synthetic close; preserve the base rule for day 0.
    limit_up[0] = close_px[0] * 1.10
    limit_down[0] = close_px[0] * 0.90
    lu = limit_up[ii, jj]
    ld = limit_down[ii, jj]
    rules["limit_up"] = lu
    rules["limit_down"] = ld
    rules["has_limit"] = True
    rules["can_buy_open"] = open_px[ii, jj] < lu
    rules["can_sell_open"] = open_px[ii, jj] > ld
    # keep unused locals explicit for lint clarity
    _ = (base_limit_up, base_limit_down)

    shares = np.array([float(meta["total_shares"][s]) for s in symbols], dtype=float)
    mcap = np.round(close_px * shares[None, :], 2)
    exp = out["exposures"]
    exp["market_cap"] = mcap[ii, jj]
    return out


def inject_signal(
    tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    config: Mapping[str, Any],
    scenario: str,
    strength: float,
    *,
    validate: bool = False,
) -> dict[str, pd.DataFrame]:
    """Inject a pre-specified linear or nonlinear monthly return signal.

    At each month-end signal we compute factor exposures from the path up to
    that close, form a cross-sectional z-score, and add ``strength * z`` of
    log return uniformly over the next entry-to-entry holding period.  The
    drift is applied to both open and close of future rows; a level shift
    persists so no artificial price jump occurs after the holding period.
    """

    scenario = str(scenario).strip().lower()
    if scenario not in {"linear", "nonlinear"}:
        raise InputError("scenario must be linear or nonlinear")
    strength = float(strength)
    if not np.isfinite(strength) or strength < 0:
        raise InputError("signal strength must be finite and non-negative")
    signs = [int(s) for s in config["signs"]]
    if len(signs) != len(SIGNAL_FACTORS):
        raise InputError("signal injection expects the canonical eight factor signs")
    dates = pd.DatetimeIndex(tables["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    open_px, close_px, turn = _frames_arrays(tables, symbols, dates)
    log_o = np.log(open_px)
    log_c = np.log(close_px)
    idx = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    sched = build_schedule(
        tables["calendar"],
        str(config.get("signal_start", "2015-01-01")),
        "2025-12-31",
        data_end=str(config.get("data_end", "2026-02-28")),
    )
    for row in sched.itertuples(index=False):
        sd = pd.Timestamp(row.signal_date)
        if sd not in idx:
            continue
        si = idx[sd]
        e = idx.get(pd.Timestamp(row.entry_date))
        x = idx.get(pd.Timestamp(row.next_entry_date))
        if e is None or x is None or x <= e or si < 121:
            continue
        z = _signal_score(log_c, turn, si, signs, scenario)
        delta = strength * z
        if not np.any(np.abs(delta) > 0):
            continue
        t = np.arange(e, len(dates))
        frac = np.minimum((t - e) / float(x - e), 1.0)
        shift = frac[:, None] * delta[None, :]
        log_o[e:] += shift
        log_c[e:] += shift
    open_new = np.exp(log_o)
    close_new = np.exp(log_c)
    out = _rebuild_from_prices(tables, meta, open_new, close_new)
    if validate:
        q = validate_tables(out)
        if not q["ok"]:
            raise InputError("injected snapshot failed validation: " + str(q["errors"][:3]))
    return out


def _ar1(rng: np.random.Generator, shape: tuple[int, ...], phi: float, sigma: float) -> np.ndarray:
    out = np.empty(shape, dtype=float)
    stat_sd = sigma / np.sqrt(max(1e-12, 1.0 - phi * phi))
    out[0] = rng.normal(0.0, stat_sd, size=shape[1:]) if len(shape) > 1 else rng.normal(0.0, stat_sd)
    for t in range(1, shape[0]):
        out[t] = phi * out[t - 1] + rng.normal(0.0, sigma, size=shape[1:]) if len(shape) > 1 else phi * out[t - 1] + rng.normal(0.0, sigma)
    return out


def apply_vol_regime(
    tables: Mapping[str, pd.DataFrame],
    meta: Mapping[str, Any],
    seed: int,
    *,
    validate: bool = False,
) -> dict[str, pd.DataFrame]:
    """Apply persistent market/stock volatility clustering without return signal."""

    dates = pd.DatetimeIndex(tables["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    open_base, close_base, _ = _frames_arrays(tables, symbols, dates)
    n, m = close_base.shape
    rng = np.random.default_rng([int(seed), 2026])
    r_over = np.zeros_like(close_base)
    r_intra = np.zeros_like(close_base)
    r_over[1:] = open_base[1:] / close_base[:-1] - 1.0
    r_intra[1:] = close_base[1:] / open_base[1:] - 1.0
    h_mkt = _ar1(rng, (n,), 0.98, 0.15)
    h_idio = _ar1(rng, (n, m), 0.96, 0.20)
    fixed = rng.normal(0.0, 0.35, size=m)
    fixed -= fixed.mean()
    mult = np.exp(0.5 * (h_mkt[:, None] + h_idio + fixed[None, :]))
    new_open = open_base.copy()
    new_close = close_base.copy()
    for t in range(1, n):
        new_open[t] = np.maximum(new_close[t - 1] * np.maximum(0.05, 1.0 + r_over[t] * mult[t]), 0.01)
        new_close[t] = np.maximum(new_open[t] * np.maximum(0.05, 1.0 + r_intra[t] * mult[t]), 0.01)
    out = _rebuild_from_prices(tables, meta, new_open, new_close)
    if validate:
        q = validate_tables(out)
        if not q["ok"]:
            raise InputError("vol-regime snapshot failed validation: " + str(q["errors"][:3]))
    return out


def build_market(
    config: Mapping[str, Any],
    seed: int,
    scenario: str = "null",
    *,
    strength: float | None = None,
    validate: bool = False,
) -> tuple[dict[str, pd.DataFrame], dict[str, Any]]:
    """Build a full synthetic market snapshot for ``null``/``linear``/``nonlinear``/``vol_regime``."""

    scenario = str(scenario).strip().lower()
    dates = pd.bdate_range(str(config["warmup_start"]), str(config["data_end"]))
    tables, meta = _build_tables(dates, int(seed), pd.Timestamp(config["data_end"]))
    if scenario == "null":
        out = tables
    elif scenario in {"linear", "nonlinear"}:
        if strength is None:
            raise InputError("strength is required for a signal scenario")
        out = inject_signal(tables, meta, config, scenario, float(strength), validate=validate)
    elif scenario in {"vol_regime", "vol"}:
        out = apply_vol_regime(tables, meta, int(seed), validate=validate)
    else:
        raise InputError(f"unknown scenario: {scenario!r}")
    if validate and scenario == "null":
        q = validate_tables(out)
        if not q["ok"]:
            raise InputError("null snapshot failed validation: " + str(q["errors"][:3]))
    return out, meta
