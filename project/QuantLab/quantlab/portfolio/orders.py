"""Order planning from signal-close information and raw board-lot rules.

The planner deliberately never receives an execution/open price.  It sizes
target quantities from the signal-day close price and NAV, rounds down to the
security's board-lot rule, nets off current holdings and emits difference
orders.  The broker decides fills at the next open with the rules that are in
force on that execution date.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Any

import numpy as np
import pandas as pd

from ..errors import InputError

__all__ = [
    "DEFAULT_LOT",
    "normalise_rules",
    "rule_for",
    "round_buy_qty",
    "round_sell_qty",
    "plan_orders",
]

DEFAULT_LOT = 100
_RULE_NUMERIC_FIELDS = ("limit_up", "limit_down")
_RULE_BOOL_FIELDS = ("has_limit", "can_buy_open", "can_sell_open")
_RULE_FIELDS = ("buy_min", "buy_step", "sell_step") + _RULE_NUMERIC_FIELDS + _RULE_BOOL_FIELDS
_ORDER_COLUMNS = [
    "symbol",
    "side",
    "requested_qty",
    "target_qty",
    "current_qty",
    "priority",
    "price_ref",
    "target_weight",
]


def _missing(value: Any) -> bool:
    if value is None:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _num(value: Any) -> float | None:
    if _missing(value):
        return None
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if np.isfinite(out) else None


def _bool_or_none(value: Any) -> bool | None:
    if _missing(value):
        return None
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        if float(value) in (0.0, 1.0):
            return bool(value)
        return bool(value)
    text = str(value).strip().lower()
    if text in {"true", "1", "yes", "y", "t"}:
        return True
    if text in {"false", "0", "no", "n", "f"}:
        return False
    return None


def _coerce_rule(rule: Mapping[str, Any] | None) -> dict[str, Any]:
    rule = dict(rule or {})
    out: dict[str, Any] = {}
    for key in ("buy_min", "buy_step", "sell_step"):
        val = _num(rule.get(key))
        if val is None or val <= 0:
            out[key] = int(DEFAULT_LOT)
        else:
            out[key] = int(round(val))
    for key in _RULE_NUMERIC_FIELDS:
        out[key] = _num(rule.get(key))
    for key in _RULE_BOOL_FIELDS:
        out[key] = _bool_or_none(rule.get(key))
    return out


def normalise_rules(rules: Any, as_of: Any = None) -> dict[str, dict[str, Any]]:
    """Return a symbol -> rule mapping after as-of (<= date) selection.

    Accepts ``None``, a single rule mapping, a mapping symbol -> rule, a
    one-row rule frame, or a ``security_rules`` frame with optional ``date``
    and ``symbol`` columns.  When ``as_of`` is given and the frame has a
    ``date`` column, only rows with date <= as_of are considered and the last
    row per symbol wins.  Lot defaults (100 shares) are filled in; boolean
    execution flags stay ``None`` when absent so the broker can distinguish
    "no rule" from an explicit False.
    """
    if rules is None:
        return {}
    cutoff = None
    if as_of is not None:
        try:
            cutoff = pd.Timestamp(as_of)
            if cutoff.tzinfo is not None:
                cutoff = cutoff.tz_convert("Asia/Shanghai").tz_localize(None)
            cutoff = cutoff.normalize()
        except Exception:
            cutoff = None

    if isinstance(rules, pd.DataFrame):
        df = rules.copy()
    elif isinstance(rules, Mapping):
        if not rules:
            return {}
        # A single rule mapping (possibly with a symbol key for one row).
        if "symbol" in rules and not isinstance(rules.get("symbol"), Mapping):
            df = pd.DataFrame([dict(rules)])
        elif any(k in _RULE_FIELDS for k in rules) and not any(
            isinstance(v, Mapping) for v in rules.values()
        ):
            return {"*": _coerce_rule(rules)}
        else:
            out_map: dict[str, dict[str, Any]] = {}
            for symbol, value in rules.items():
                if isinstance(value, Mapping):
                    out_map[str(symbol)] = _coerce_rule(value)
                elif any(k in _RULE_FIELDS for k in rules):
                    # Mapping with common keys plus symbols is ambiguous.
                    raise InputError("rules mapping must be symbol -> rule or a single rule")
                else:
                    raise InputError(f"rules for {symbol!r} must be a mapping")
            if "*" in out_map:
                base = out_map.pop("*")
                return {"*": base, **out_map}
            return out_map
    else:
        try:
            df = pd.DataFrame(rules)
        except Exception as exc:  # pragma: no cover - defensive
            raise InputError(f"cannot interpret rules: {exc}") from exc

    if df.empty:
        return {}
    if "symbol" not in df.columns:
        if len(df) == 1 and any(c in _RULE_FIELDS for c in df.columns):
            return {"*": _coerce_rule(df.iloc[0].to_dict())}
        raise InputError("rules frame needs a 'symbol' column (or be a single rule row)")

    df["symbol"] = df["symbol"].map(str)
    if "date" in df.columns:
        df["date"] = pd.to_datetime(df["date"], errors="coerce").dt.normalize()
        if cutoff is not None:
            df = df.loc[(df["date"].notna()) & (df["date"] <= cutoff)]
        df = df.sort_values(["symbol", "date"], kind="mergesort")
        df = df.drop_duplicates("symbol", keep="last")
    else:
        df = df.drop_duplicates("symbol", keep="last")
    out: dict[str, dict[str, Any]] = {}
    for row in df.to_dict("records"):
        out[str(row["symbol"])] = _coerce_rule(row)
    return out


def rule_for(
    rules_map: Mapping[str, Mapping[str, Any]] | None, symbol: str
) -> dict[str, Any]:
    """Resolve defaults, optional global rule and symbol-specific overrides."""
    base = _coerce_rule({})
    if not rules_map:
        return base
    if "*" in rules_map:
        base.update(_coerce_rule(rules_map["*"]))
    if symbol in rules_map:
        base.update(_coerce_rule(rules_map[symbol]))
    return base


def round_buy_qty(raw_qty: float, buy_min: int, buy_step: int) -> int:
    """Largest compliant buy quantity <= raw_qty.

    Valid quantities are ``buy_min + k * buy_step`` for integer k >= 0.
    """
    if raw_qty is None or not np.isfinite(raw_qty) or raw_qty <= 0:
        return 0
    buy_min = int(buy_min) if buy_min and buy_min > 0 else 0
    buy_step = int(buy_step) if buy_step and buy_step > 0 else 1
    if raw_qty + 1e-9 < buy_min:
        return 0
    units = math.floor((float(raw_qty) - buy_min) / buy_step + 1e-9)
    qty = buy_min + int(units) * buy_step
    return max(int(qty), 0)


def round_sell_qty(
    requested_qty: float,
    current_qty: float,
    target_qty: float,
    sell_step: int,
) -> int:
    """Round a sell request down to a compliant quantity.

    A full exit (``target_qty <= 0`` or ``requested_qty >= current_qty``) is
    allowed to include the odd-lot remainder.  Partial sells are rounded down
    to ``sell_step`` because odd lots can only be sold in one order.
    """
    if requested_qty is None or not np.isfinite(requested_qty) or requested_qty <= 0:
        return 0
    step = int(sell_step) if sell_step and sell_step > 1 else 1
    requested = int(math.floor(float(requested_qty) + 1e-9))
    current = float(current_qty)
    if requested <= 0:
        return 0
    if target_qty is not None and float(target_qty) <= 1e-9:
        return min(requested, int(math.floor(current + 1e-9)))
    if requested >= int(math.floor(current + 1e-9)) - 1:
        return min(requested, int(math.floor(current + 1e-9)))
    if step <= 1:
        return requested
    return int(math.floor(requested / step + 1e-9)) * step


def _coerce_positions(positions: Any) -> dict[str, float]:
    if positions is None:
        return {}
    if isinstance(positions, pd.DataFrame):
        if "symbol" not in positions.columns:
            raise InputError("positions frame needs a 'symbol' column")
        qty_col = None
        for candidate in ("qty", "current_qty", "quantity", "position"):
            if candidate in positions.columns:
                qty_col = candidate
                break
        if qty_col is None:
            raise InputError("positions frame needs a qty column")
        out: dict[str, float] = {}
        for row in positions.itertuples(index=False):
            symbol = str(getattr(row, "symbol"))
            qty = _num(getattr(row, qty_col))
            if qty is None:
                raise InputError(f"missing quantity for position {symbol}")
            out[symbol] = out.get(symbol, 0.0) + float(qty)
    elif isinstance(positions, pd.Series):
        out = {str(k): float(_num(v) or 0.0) for k, v in positions.items()}
    elif isinstance(positions, Mapping):
        out = {}
        for symbol, value in positions.items():
            if isinstance(value, Mapping):
                qty = None
                for key in ("qty", "current_qty", "quantity", "position"):
                    if key in value:
                        qty = _num(value[key])
                        break
                if qty is None:
                    raise InputError(f"missing quantity for position {symbol}")
                out[str(symbol)] = float(qty)
            else:
                qty = _num(value)
                if qty is None:
                    raise InputError(f"invalid quantity for position {symbol}")
                out[str(symbol)] = float(qty)
    else:
        raise InputError("positions must be a mapping, Series or DataFrame")
    for symbol, qty in out.items():
        if not np.isfinite(qty) or qty < -1e-9:
            raise InputError(f"invalid/negative position quantity for {symbol}: {qty}")
    return {s: q for s, q in out.items() if abs(q) > 1e-12}


def _coerce_price_map(prices: Any) -> dict[str, float]:
    if prices is None:
        return {}
    if isinstance(prices, pd.DataFrame):
        df = prices.copy()
        if "symbol" in df.columns:
            price_col = None
            for candidate in ("close", "price", "mark_price", "close_price"):
                if candidate in df.columns:
                    price_col = candidate
                    break
            if price_col is None:
                raise InputError("price frame needs a close/price column")
            if "date" in df.columns:
                df = df.sort_values("date", kind="mergesort")
            df = df.drop_duplicates("symbol", keep="last")
            out: dict[str, float] = {}
            for row in df.itertuples(index=False):
                val = _num(getattr(row, price_col))
                if val is not None and val > 0:
                    out[str(getattr(row, "symbol"))] = float(val)
            return out
        if len(df) == 1 and "close" not in df.columns and "price" not in df.columns:
            row = df.iloc[0]
            return {
                str(k): float(v)
                for k, v in row.items()
                if _num(v) is not None and float(v) > 0
            }
        # Index = symbol, one numeric price column.
        numeric = [c for c in df.columns if pd.api.types.is_numeric_dtype(df[c])]
        if len(numeric) == 1:
            s = df[numeric[0]]
            return {
                str(k): float(v)
                for k, v in s.items()
                if _num(v) is not None and float(v) > 0
            }
        raise InputError("cannot interpret price frame; pass a symbol->price mapping")
    if isinstance(prices, pd.Series):
        out = {}
        for k, v in prices.items():
            val = _num(v)
            if val is not None and val > 0:
                out[str(k)] = float(val)
        return out
    if isinstance(prices, Mapping):
        out = {}
        for k, v in prices.items():
            if isinstance(v, Mapping):
                val = None
                for key in ("close", "price", "mark_price", "open"):
                    if key in v:
                        val = _num(v[key])
                        break
            else:
                val = _num(v)
            if val is not None and val > 0:
                out[str(k)] = float(val)
        return out
    raise InputError("close_prices must be a mapping, Series or DataFrame")


def _coerce_targets(targets: Any) -> pd.DataFrame:
    if targets is None:
        return pd.DataFrame(columns=["symbol", "target_weight"])
    if isinstance(targets, Mapping):
        if not targets:
            return pd.DataFrame(columns=["symbol", "target_weight"])
        rows = []
        for symbol, value in targets.items():
            if isinstance(value, Mapping):
                rows.append({"symbol": symbol, **dict(value)})
            else:
                rows.append({"symbol": symbol, "target_weight": value})
        df = pd.DataFrame(rows)
    elif isinstance(targets, pd.Series):
        df = targets.rename("target_weight").reset_index()
        if "symbol" not in df.columns:
            df = df.rename(columns={df.columns[0]: "symbol"})
    elif isinstance(targets, pd.DataFrame):
        df = targets.copy()
    else:
        df = pd.DataFrame(targets)
    if df.empty:
        return pd.DataFrame(columns=["symbol", "target_weight"])
    if "symbol" not in df.columns or "target_weight" not in df.columns:
        raise InputError("targets must contain 'symbol' and 'target_weight'")
    if df["symbol"].isna().any():
        raise InputError("targets contains a missing symbol")
    df["symbol"] = df["symbol"].astype(str)
    if df["symbol"].duplicated().any():
        dups = sorted(df.loc[df["symbol"].duplicated(), "symbol"].unique())[:5]
        raise InputError(f"duplicate target symbols: {dups}")
    tw = pd.to_numeric(df["target_weight"], errors="coerce")
    if tw.isna().any():
        bad = sorted(df.loc[tw.isna(), "symbol"].tolist())[:5]
        raise InputError(f"target weights contain missing/non-numeric values: {bad}")
    arr = tw.to_numpy(dtype=float)
    if not np.isfinite(arr).all():
        raise InputError("target weights must be finite")
    if (arr < -1e-12).any():
        raise InputError("target weights must be non-negative")
    if (arr > 1.0 + 1e-9).any():
        raise InputError("a single target weight cannot exceed 1")
    if float(arr.sum()) > 1.0 + 1e-6:
        raise InputError(
            f"target weights sum to {float(arr.sum()):.10f}, which exceeds 1 (leverage is not allowed)"
        )
    df["target_weight"] = tw.astype(float)
    # Tiny solver negatives are accepted and clipped.
    df.loc[df["target_weight"] < 0, "target_weight"] = 0.0
    return df.reset_index(drop=True)


def _priority_series(targets: pd.DataFrame) -> pd.Series:
    """Use explicit priority, else score, else -rank, else target weight."""
    n = len(targets)
    fallback = targets["target_weight"].astype(float).to_numpy()
    if "priority" in targets.columns:
        p = pd.to_numeric(targets["priority"], errors="coerce").to_numpy(dtype=float)
        p = np.where(np.isfinite(p), p, fallback)
        return pd.Series(p)
    if "score" in targets.columns:
        p = pd.to_numeric(targets["score"], errors="coerce").to_numpy(dtype=float)
        p = np.where(np.isfinite(p), p, fallback)
        return pd.Series(p)
    if "rank" in targets.columns:
        p = pd.to_numeric(targets["rank"], errors="coerce").to_numpy(dtype=float)
        p = np.where(np.isfinite(p), -p, fallback)
        return pd.Series(p)
    return pd.Series(fallback)


def plan_orders(
    targets: Any,
    positions: Any,
    close_prices: Any,
    nav: float,
    rules: Any,
    *,
    signal_date: Any = None,
    execution_date: Any = None,
) -> pd.DataFrame:
    """Plan difference orders using signal-close prices and lot rules only.

    Parameters
    ----------
    targets:
        Per-signal target weights (DataFrame ``symbol,target_weight`` plus
        optional ``score`` / ``rank`` / ``priority``).  A mapping
        symbol -> weight also works.  Symbols absent from targets get target
        weight zero, so old holdings outside the new list are sold.
    positions:
        Current holdings at the signal close (mapping symbol -> qty, or a
        frame with symbol/qty).
    close_prices:
        Raw signal-day close prices by symbol.
    nav:
        Equity at the signal close used as the target sizing base.
    rules:
        Security rules as known at the signal date (mapping, symbol -> rule,
        or frame).  ``buy_min``, ``buy_step``, ``sell_step`` are honoured.

    Returns
    -------
    DataFrame with ``symbol, side, requested_qty, target_qty, current_qty,
    priority, price_ref, target_weight``.  Sells come first in symbol order,
    then buys sorted by priority descending and symbol ascending.
    """
    tdf = _coerce_targets(targets)
    pos = _coerce_positions(positions)
    if nav is None or not np.isfinite(float(nav)) or float(nav) <= 0:
        raise InputError(f"nav must be positive and finite, got {nav!r}")
    nav = float(nav)
    prices = _coerce_price_map(close_prices)
    rules_map = normalise_rules(rules)

    tmap = {str(r.symbol): float(r.target_weight) for r in tdf.itertuples(index=False)}
    if "priority" in tdf.columns or "score" in tdf.columns or "rank" in tdf.columns:
        prio = _priority_series(tdf)
        pmap = {str(s): float(p) for s, p in zip(tdf["symbol"], prio)}
    else:
        pmap = {str(s): float(w) for s, w in tmap.items()}

    symbols = list(tmap.keys()) + sorted(s for s in pos if s not in tmap)
    rows: list[dict[str, Any]] = []
    for symbol in symbols:
        weight = float(tmap.get(symbol, 0.0))
        current = float(pos.get(symbol, 0.0))
        price = prices.get(symbol)
        rule = rule_for(rules_map, symbol)
        buy_min = int(rule["buy_min"])
        buy_step = int(rule["buy_step"])
        sell_step = int(rule["sell_step"])

        if weight <= 0:
            target_qty = 0
        elif price is None or not np.isfinite(price) or price <= 0:
            # A target name with no known close cannot be sized; keep any
            # existing holding rather than forcing a blind liquidation.
            target_qty = int(math.floor(current + 1e-9)) if current > 0 else 0
        else:
            raw_qty = weight * nav / float(price)
            target_qty = round_buy_qty(raw_qty, buy_min, buy_step)

        current_int = int(math.floor(current + 1e-9))
        if target_qty > current_int:
            requested = target_qty - current_int
            side = "buy"
            priority = float(pmap.get(symbol, weight))
        elif current_int > target_qty:
            diff = current_int - target_qty
            requested = round_sell_qty(diff, current_int, target_qty, sell_step)
            side = "sell"
            priority = float(pmap.get(symbol, 0.0))
        else:
            continue
        if requested <= 0:
            continue
        rows.append(
            {
                "symbol": symbol,
                "side": side,
                "requested_qty": int(requested),
                "target_qty": int(target_qty),
                "current_qty": current_int if abs(current - current_int) < 1e-9 else current,
                "priority": priority,
                "price_ref": float(price) if price is not None else np.nan,
                "target_weight": weight,
            }
        )

    if not rows:
        return pd.DataFrame(columns=_ORDER_COLUMNS)
    out = pd.DataFrame(rows, columns=_ORDER_COLUMNS)
    sells = out.loc[out["side"] == "sell"].sort_values("symbol", kind="mergesort")
    buys = out.loc[out["side"] == "buy"].copy()
    buys["_neg_priority"] = -buys["priority"].astype(float)
    buys = buys.sort_values(["_neg_priority", "symbol"], kind="mergesort").drop(
        columns="_neg_priority"
    )
    out = pd.concat([sells, buys], ignore_index=True)
    return out.loc[:, _ORDER_COLUMNS].reset_index(drop=True)
