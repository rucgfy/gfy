import math


def max_drawdown(values):
    """Return the maximum drawdown ratio for positive finite values."""
    if not values:
        raise ValueError("values must not be empty")

    peak = None
    max_drawdown_ratio = 0.0
    for raw_value in values:
        try:
            value = float(raw_value)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("all values must be positive finite numbers") from exc
        if not math.isfinite(value) or value <= 0:
            raise ValueError("all values must be positive finite numbers")

        if peak is None:
            peak = value
            continue
        if value > peak:
            peak = value
            continue
        drawdown = (peak - value) / peak
        if drawdown > max_drawdown_ratio:
            max_drawdown_ratio = drawdown

    return max_drawdown_ratio
