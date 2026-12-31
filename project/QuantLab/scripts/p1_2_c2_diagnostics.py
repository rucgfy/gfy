r"""P1.2 C2 diagnostics: hand example and generator-vs-model cross-section scope.

Run from the repository root::

    .\.venv\Scripts\python.exe scripts\p1_2_c2_diagnostics.py

The script is read-only with respect to code and existing data.  It writes four
new evidence files under ``reports/synthetic_v2/tables/`` (the hand example is
the deliverable required by task-5; the scope tables support the P1.2 note):

    p1_2_hand_example.csv
    p1_2_scope_diagnostic.csv          per signal date, seed 501 nonlinear
    p1_2_scope_symbol_example.csv      per symbol on the worst-scope date
    p1_2_scope_diagnostic.json         config, replay check and aggregates

Existing artifacts are never overwritten: if a target already exists with
different content the script raises and leaves the file untouched (move or
rename it explicitly by hand, then re-run).  Identical content is accepted as
a no-op so the evidence can be re-verified.

What the scope diagnostic does
------------------------------
* Builds the seed-501 synthetic market for the short 2018-01-01..2020-12-31
  window (warmup 2018, signals 2019-01-01..2020-06-30) in the ``null`` and
  ``nonlinear`` (strength 0.02, the v1 protocol nonlinear strength) scenarios.
* Computes the real scorer features/scores and attaches the C2 feature on the
  eligible universe rows only, exactly as the model layer sees them.
* Replays ``phase2_dgp.inject_signal`` read-only from the null snapshot to
  capture the generator's *latent* nonlinear signal vector over all 64
  simulated securities at each signal date.  The replay is verified against
  the built nonlinear bars after the generator's 2-decimal price rounding.
* Compares, on the common active-member / eligible pool (60 securities), the
  generator latent drift (64-security cross-section) with the C2 feature
  (60-security eligible cross-section), and also recomputes the same DGP
  nonlinear formula on the 60-security pool from scorer raw factors.
  That isolates cross-section scope from the functional form.
* The diagnostic never feeds latent drift or future returns into the feature;
  it only measures the difference after the fact.

Price precision: the generator reads ``bars["close"]`` and the feature layer
reads ``bars["adj_close"]``; the script records whether they are identical
and whether the replay reproduces the built prices after rounding.  The
synthetic fixture here has ``adj_close == close`` and both use the same
2-decimal rounded prices, so any gap measured below is a cross-section scope
difference, not a price-source difference.  (The separate 0.05-yuan minimum
price floor audit belongs to P2, not this diagnostic.)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from quantlab.config import load_config
from quantlab.data.calendar import build_schedule
from quantlab.experiments.phase2_dgp import _frames_arrays, _signal_score, build_market
from quantlab.pipeline import _compute_scores_for_schedule, _score_panel
from quantlab.research.interaction import (
    DEFAULT_CLIP,
    INTERACTION_PCT_COLUMN,
    LOW_VOL_PCT_COLUMNS,
    MOMENTUM_PCT_COLUMNS,
    ZERO_VARIANCE_TOL,
    attach_interaction_feature,
    interaction_from_components,
)

DEFAULT_OUT = ROOT / "reports" / "synthetic_v2" / "tables"
HAND_COLUMNS: list[str] = [
    "example",
    "signal_date",
    "symbol",
    "n_group",
    "clip",
    *MOMENTUM_PCT_COLUMNS,
    *LOW_VOL_PCT_COLUMNS,
    "M",
    "V",
    "z_M_unclipped",
    "z_M",
    "z_V_unclipped",
    "z_V",
    "product_zM_zV",
    "z_product_unclipped",
    "INTERACTION_pct",
    "clip_applied",
    "note",
]


# ---------------------------------------------------------------------------
# Small hand-checkable z-score helpers (independent of the production path)
# ---------------------------------------------------------------------------
def _raw_z(values: Any) -> np.ndarray:
    """Unclipped ddof=1 z-score over finite values; NaN where undefined."""

    x = np.asarray(values, dtype="float64")
    out = np.full(x.shape, np.nan, dtype="float64")
    finite = np.isfinite(x)
    if int(finite.sum()) < 2:
        return out
    sd = float(x[finite].std(ddof=1))
    if not np.isfinite(sd) or sd <= ZERO_VARIANCE_TOL:
        return out
    out[finite] = (x[finite] - float(x[finite].mean())) / sd
    return out


def _clip_z(values: Any, clip: float = DEFAULT_CLIP) -> np.ndarray:
    """Clipped ddof=1 z-score; zero-variance/non-finite inputs give zero."""

    raw = _raw_z(values)
    out = np.zeros(raw.shape, dtype="float64")
    finite = np.isfinite(raw)
    out[finite] = np.clip(raw[finite], -float(clip), float(clip))
    out[out == 0.0] = 0.0
    return out


def _metric(stat: float) -> float | None:
    value = float(stat)
    return value if np.isfinite(value) else None


# ---------------------------------------------------------------------------
# Hand example
# ---------------------------------------------------------------------------
def _group_rows(
    *,
    example: str,
    signal_date: str,
    symbols: list[str],
    mom_pcts: list[tuple[float, float, float]],
    vol_pcts: list[tuple[float, float]],
    note: str,
    clip: float = DEFAULT_CLIP,
) -> pd.DataFrame:
    n = len(symbols)
    assert len(mom_pcts) == n and len(vol_pcts) == n
    mom_arr = np.asarray(mom_pcts, dtype="float64")
    vol_arr = np.asarray(vol_pcts, dtype="float64")
    m_values = mom_arr.mean(axis=1)
    v_values = vol_arr.mean(axis=1)
    z_m_raw = _raw_z(m_values)
    z_v_raw = _raw_z(v_values)
    z_m = _clip_z(m_values, clip=clip)
    z_v = _clip_z(v_values, clip=clip)
    product = z_m * z_v
    z_product_raw = _raw_z(product)
    interaction = _clip_z(product, clip=clip)
    # The production helper must reproduce the same arithmetic.
    library_value = interaction_from_components(m_values, v_values, clip=clip)
    np.testing.assert_allclose(interaction, library_value, rtol=0.0, atol=1e-15)

    clip_applied = np.zeros(n, dtype=bool)
    for raw in (z_m_raw, z_v_raw, z_product_raw):
        finite = np.isfinite(raw)
        clip_applied |= finite & (np.abs(raw) > float(clip))

    rows: list[dict[str, Any]] = []
    for i, symbol in enumerate(symbols):
        rows.append(
            {
                "example": example,
                "signal_date": signal_date,
                "symbol": symbol,
                "n_group": n,
                "clip": float(clip),
                "MOM20_pct": float(mom_arr[i, 0]),
                "MOM60_pct": float(mom_arr[i, 1]),
                "MOM120_pct": float(mom_arr[i, 2]),
                "VOL20_pct": float(vol_arr[i, 0]),
                "VOL60_pct": float(vol_arr[i, 1]),
                "M": float(m_values[i]),
                "V": float(v_values[i]),
                "z_M_unclipped": float(z_m_raw[i]),
                "z_M": float(z_m[i]),
                "z_V_unclipped": float(z_v_raw[i]),
                "z_V": float(z_v[i]),
                "product_zM_zV": float(product[i]),
                "z_product_unclipped": float(z_product_raw[i]),
                "INTERACTION_pct": float(interaction[i]),
                "clip_applied": bool(clip_applied[i]),
                "note": note,
            }
        )
    return pd.DataFrame(rows)


def build_hand_example() -> pd.DataFrame:
    """Build the 8-stock hand example plus zero-variance and clipping cases."""

    # 1) Main example: 8 stocks, each factor percentile is a permutation of
    #    {1/8, ..., 8/8}; M and V are therefore known thirds/halves.
    mom_ranks = [
        (8, 8, 7),
        (7, 6, 8),
        (6, 7, 6),
        (5, 5, 5),
        (4, 4, 3),
        (3, 2, 4),
        (2, 3, 2),
        (1, 1, 1),
    ]
    vol_ranks = [(8, 8), (2, 2), (7, 7), (4, 4), (6, 6), (1, 1), (5, 5), (3, 3)]
    main = _group_rows(
        example="main_8_stocks",
        signal_date="2020-01-31",
        symbols=[f"S{i + 1}" for i in range(8)],
        mom_pcts=[tuple(r / 8.0 for r in row) for row in mom_ranks],
        vol_pcts=[tuple(r / 8.0 for r in row) for row in vol_ranks],
        note="8-stock main example; all |z| <= 3 so clip does not bind",
    )

    # 2) M constant (all momentum percentiles tied at 0.5): z(M) = 0, so the
    #    product is zero even though V varies; the final z is zero variance.
    zero_m = _group_rows(
        example="zero_momentum_variance_6",
        signal_date="2020-02-28",
        symbols=[f"B{i + 1}" for i in range(6)],
        mom_pcts=[(0.5, 0.5, 0.5) for _ in range(6)],
        vol_pcts=[(i / 6.0, i / 6.0) for i in range(1, 7)],
        note="M constant 0.5 -> z(M)=0 -> product=0 -> INTERACTION=0",
    )

    # 3) M and V share the same two-level pattern: z(M)=z(V)=+/-0.912871,
    #    so the product is constant 0.833333 and final z is zero variance.
    hi_lo = [(0.75, 0.75, 0.75)] * 3 + [(0.25, 0.25, 0.25)] * 3
    zero_final = _group_rows(
        example="zero_final_variance_6",
        signal_date="2020-03-31",
        symbols=[f"Z{i + 1}" for i in range(6)],
        mom_pcts=hi_lo,
        vol_pcts=[(0.75, 0.75)] * 3 + [(0.25, 0.25)] * 3,
        note="z(M)=z(V)=+/-0.912871 -> product constant -> final z=0",
    )

    # 4) 20 stocks, one outlier at 1.0 and 19 tied at 0.5: z(M)=z(V) raw
    #    4.248529 -> clipped to 3; product 9; final raw 4.248529 -> 3.
    clip_mom = [(1.0, 1.0, 1.0)] + [(0.5, 0.5, 0.5)] * 19
    clip_vol = [(1.0, 1.0)] + [(0.5, 0.5)] * 19
    clipped = _group_rows(
        example="clipped_20",
        signal_date="2020-04-30",
        symbols=[f"C{i + 1:02d}" for i in range(20)],
        mom_pcts=clip_mom,
        vol_pcts=clip_vol,
        note="20-stock outlier: raw z=4.248529 clipped to 3 at z(M), z(V) and final; others -0.223607",
    )

    out = pd.concat([main, zero_m, zero_final, clipped], ignore_index=True)
    out = out.loc[:, HAND_COLUMNS]

    # Verify the production attachment path on the same percentile panel.
    inp = out[["signal_date", "symbol", *MOMENTUM_PCT_COLUMNS, *LOW_VOL_PCT_COLUMNS]].copy()
    attached = attach_interaction_feature(inp)
    joined = out[["signal_date", "symbol", "INTERACTION_pct"]].merge(
        attached[["signal_date", "symbol", "INTERACTION_pct"]],
        on=["signal_date", "symbol"],
        suffixes=("_hand", "_library"),
        validate="one_to_one",
    )
    np.testing.assert_allclose(
        joined["INTERACTION_pct_hand"].to_numpy(dtype=float),
        joined["INTERACTION_pct_library"].to_numpy(dtype=float),
        rtol=0.0,
        atol=1e-15,
    )
    return out


# ---------------------------------------------------------------------------
# DGP replay and scope diagnostic
# ---------------------------------------------------------------------------
def diagnostic_config() -> dict[str, Any]:
    """Short seed-501 window: warmup 2018, signals 2019-01-01..2020-06-30."""

    cfg = load_config(str(ROOT / "configs" / "demo.toml"))
    cfg.update(
        {
            "warmup_start": "2018-01-01",
            "signal_start": "2019-01-01",
            "dev_end": "2020-06-30",
            "holdout_start": "2020-07-01",
            "holdout_end": "2020-12-31",
            "data_end": "2020-12-31",
        }
    )
    return cfg


def replay_dgp_latent(
    tables_null: dict[str, pd.DataFrame],
    meta: dict[str, Any],
    cfg: dict[str, Any],
    *,
    scenario: str,
    strength: float,
    target_dates: set[pd.Timestamp],
) -> tuple[dict[pd.Timestamp, np.ndarray], np.ndarray, np.ndarray, list[str], pd.DatetimeIndex, pd.DataFrame]:
    """Replay ``inject_signal`` read-only and capture the latent z vector.

    This mirrors the loop in ``phase2_dgp.inject_signal`` exactly (same
    schedule, same log-price accumulation, same final rounding) without
    writing anything.  It exists only so the diagnostic can compare the
    generator's 64-security latent drift with the 60-security feature.
    """

    dates = pd.DatetimeIndex(tables_null["calendar"]["date"])
    symbols = [str(s) for s in meta["symbols"]]
    open_px, close_px, turn = _frames_arrays(tables_null, symbols, dates)
    log_o = np.log(open_px)
    log_c = np.log(close_px)
    idx = {pd.Timestamp(d): i for i, d in enumerate(dates)}
    sched = build_schedule(
        tables_null["calendar"],
        str(cfg.get("signal_start", "2015-01-01")),
        "2025-12-31",
        data_end=str(cfg.get("data_end", "2026-02-28")),
    )
    signs = [int(s) for s in cfg["signs"]]
    captured: dict[pd.Timestamp, np.ndarray] = {}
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
        if sd in target_dates:
            captured[sd] = np.asarray(z, dtype="float64").copy()
        delta = float(strength) * z
        if not np.any(np.abs(delta) > 0):
            continue
        t = np.arange(e, len(dates))
        frac = np.minimum((t - e) / float(x - e), 1.0)
        shift = frac[:, None] * delta[None, :]
        log_o[e:] += shift
        log_c[e:] += shift
    return captured, log_o, log_c, symbols, dates, sched


def _active_members(members: pd.DataFrame, signal_date: pd.Timestamp) -> set[str]:
    in_dates = pd.to_datetime(members["in_date"])
    out_dates = pd.to_datetime(members["out_date"])
    active = (in_dates <= signal_date) & (out_dates.isna() | (out_dates > signal_date))
    return set(members.loc[active, "symbol"].astype(str))


def _pool60_interaction(
    features: pd.DataFrame, signal_date: pd.Timestamp, symbols: list[str], signs: dict[str, int]
) -> dict[str, np.ndarray]:
    """Recompute the DGP nonlinear formula on the eligible 60-security pool."""

    fs = features.loc[features["date"] == signal_date].set_index("symbol").loc[symbols]
    pct: dict[str, np.ndarray] = {}
    for col in (*MOMENTUM_PCT_COLUMNS, *LOW_VOL_PCT_COLUMNS):
        raw_name = col[: -len("_pct")]
        raw = fs[raw_name].to_numpy(dtype="float64") * float(signs[raw_name])
        pct[col] = pd.Series(raw).rank(method="average", pct=True).to_numpy(dtype="float64")
    m = np.mean([pct[c] for c in MOMENTUM_PCT_COLUMNS], axis=0)
    v = np.mean([pct[c] for c in LOW_VOL_PCT_COLUMNS], axis=0)
    z_m = _clip_z(m)
    z_v = _clip_z(v)
    inter = _clip_z(z_m * z_v)
    return {"M": m, "V": v, "z_M": z_m, "z_V": z_v, "INTERACTION_pct": inter}


def run_scope_diagnostic(
    cfg: dict[str, Any],
    *,
    seed: int = 501,
    strength: float = 0.02,
    scenario: str = "nonlinear",
) -> tuple[pd.DataFrame, pd.DataFrame, dict[str, Any]]:
    """Compare the DGP 64-security latent drift with the eligible-pool C2 feature."""

    if scenario != "nonlinear":
        raise ValueError("the P1.2 scope diagnostic compares the nonlinear generator")
    null_tables, meta = build_market(cfg, int(seed), "null", validate=True)
    signal_tables, _ = build_market(cfg, int(seed), scenario, strength=float(strength), validate=True)
    schedule = build_schedule(
        signal_tables["calendar"], cfg["signal_start"], cfg["dev_end"], data_end=cfg["dev_end"]
    )
    signal_dates = [pd.Timestamp(d).normalize() for d in schedule["signal_date"]]
    features, scores, _targets, coverage = _compute_scores_for_schedule(signal_tables, schedule, cfg)
    panel = attach_interaction_feature(_score_panel(scores, cfg))

    captured, log_o, log_c, symbols, dates, _full_sched = replay_dgp_latent(
        null_tables, meta, cfg, scenario=scenario, strength=float(strength),
        target_dates=set(signal_dates),
    )
    bars = signal_tables["bars"]
    actual_close = bars.pivot(index="date", columns="symbol", values="close").reindex(
        index=dates, columns=symbols
    ).to_numpy(dtype="float64")
    actual_open = bars.pivot(index="date", columns="symbol", values="open").reindex(
        index=dates, columns=symbols
    ).to_numpy(dtype="float64")
    replay_close = np.maximum(np.round(np.exp(log_c), 2), 0.01)
    replay_open = np.maximum(np.round(np.exp(log_o), 2), 0.01)
    replay_close_diff = float(np.max(np.abs(actual_close - replay_close)))
    replay_open_diff = float(np.max(np.abs(actual_open - replay_open)))

    signs = {str(f): int(s) for f, s in zip(cfg["factors"], cfg["signs"])}
    symbol_pos = {s: i for i, s in enumerate(symbols)}
    members = null_tables["members"]
    rows: list[dict[str, Any]] = []
    snapshots: dict[pd.Timestamp, dict[str, Any]] = {}
    for sd in signal_dates:
        g = panel.loc[panel["signal_date"] == sd].sort_values("symbol").reset_index(drop=True)
        if g.empty or sd not in captured:
            continue
        z64 = captured[sd]
        z_sub = g["symbol"].map(lambda s: float(z64[symbol_pos[str(s)]])).to_numpy(dtype="float64")
        inter = g[INTERACTION_PCT_COLUMN].to_numpy(dtype="float64")
        pool = _pool60_interaction(features, sd, g["symbol"].tolist(), signs)
        pool_diff = float(np.max(np.abs(pool["INTERACTION_pct"] - inter)))
        n_top = int(min(30, len(g)))
        top_c2 = set(g.nlargest(n_top, INTERACTION_PCT_COLUMN)["symbol"].astype(str))
        top_dgp = set(
            g.assign(_z=z_sub).nlargest(n_top, "_z")["symbol"].astype(str)
        )
        pearson = float(pd.Series(inter).corr(pd.Series(z_sub), method="pearson"))
        spearman = float(pd.Series(inter).corr(pd.Series(z_sub), method="spearman"))
        diff = inter - z_sub
        active = _active_members(members, sd)
        eligible = set(g["symbol"].astype(str))
        record = {
            "seed": int(seed),
            "scenario": scenario,
            "strength": float(strength),
            "signal_date": sd.strftime("%Y-%m-%d"),
            "n_dgp_universe": int(len(symbols)),
            "n_active_members": int(len(active)),
            "n_eligible": int(len(g)),
            "n_non_members": int(len(symbols) - len(active)),
            "n_eligible_not_member": int(len(eligible - active)),
            "n_members_not_eligible": int(len(active - eligible)),
            "pearson": pearson,
            "spearman": spearman,
            "top30_overlap": int(len(top_c2 & top_dgp)),
            "top30_size": n_top,
            "max_abs_diff": float(np.max(np.abs(diff))),
            "mean_abs_diff": float(np.mean(np.abs(diff))),
            "opposite_sign_count": int((inter * z_sub < 0).sum()),
            "pool60_recompute_vs_c2_max_abs": pool_diff,
            "c2_std": float(np.std(inter, ddof=1)),
            "dgp_latent_std": float(np.std(z_sub, ddof=1)),
            "members_source": "active members from tables[members] left-closed/right-open",
        }
        rows.append(record)
        snapshots[sd] = {
            "g": g,
            "z_sub": z_sub,
            "inter": inter,
            "pool": pool,
            "top_c2": top_c2,
            "top_dgp": top_dgp,
            "active": active,
        }

    per_date = pd.DataFrame(rows)
    if per_date.empty:
        raise RuntimeError("scope diagnostic produced no signal dates")
    worst_row = per_date.loc[per_date["max_abs_diff"].idxmax()]
    worst_date = pd.Timestamp(worst_row["signal_date"])
    snap = snapshots[worst_date]
    g = snap["g"]
    z_sub = snap["z_sub"]
    inter = snap["inter"]
    pool = snap["pool"]
    z64 = captured[worst_date]
    eligible = g["symbol"].astype(str).tolist()
    elig_pos = {s: i for i, s in enumerate(eligible)}
    z_rank = pd.Series(z_sub, index=eligible).rank(ascending=False, method="min")
    c2_rank = pd.Series(inter, index=eligible).rank(ascending=False, method="min")
    n_top = int(min(30, len(g)))
    symbol_rows: list[dict[str, Any]] = []
    for i, s in enumerate(symbols):
        member = bool(s in snap["active"])
        pos = elig_pos.get(s)
        z_val = float(z64[i])
        entry: dict[str, Any] = {
            "seed": int(seed),
            "scenario": scenario,
            "strength": float(strength),
            "signal_date": worst_date.strftime("%Y-%m-%d"),
            "symbol": s,
            "is_active_member": member,
            "in_eligible_pool": pos is not None,
            "z_dgp_latent": z_val,
            "dgp_style_pool60": np.nan,
            "c2_interaction": np.nan,
            "c2_minus_dgp": np.nan,
            "M_pool60": np.nan,
            "V_pool60": np.nan,
            "z_M_pool60": np.nan,
            "z_V_pool60": np.nan,
            "rank_dgp_eligible": np.nan,
            "rank_c2_eligible": np.nan,
            "top30_dgp_eligible": False,
            "top30_c2": False,
        }
        if pos is not None:
            entry.update(
                {
                    "dgp_style_pool60": float(pool["INTERACTION_pct"][pos]),
                    "c2_interaction": float(inter[pos]),
                    "c2_minus_dgp": float(inter[pos] - z_val),
                    "M_pool60": float(pool["M"][pos]),
                    "V_pool60": float(pool["V"][pos]),
                    "z_M_pool60": float(pool["z_M"][pos]),
                    "z_V_pool60": float(pool["z_V"][pos]),
                    "rank_dgp_eligible": float(z_rank.loc[s]),
                    "rank_c2_eligible": float(c2_rank.loc[s]),
                    "top30_dgp_eligible": bool(float(z_rank.loc[s]) <= n_top),
                    "top30_c2": bool(float(c2_rank.loc[s]) <= n_top),
                }
            )
        symbol_rows.append(entry)
    symbol_example = pd.DataFrame(symbol_rows).sort_values(
        ["z_dgp_latent", "symbol"], ascending=[False, True], kind="mergesort"
    ).reset_index(drop=True)

    bars_close = bars["close"].to_numpy(dtype="float64")
    bars_adj = bars["adj_close"].to_numpy(dtype="float64")
    price_precision = {
        "bars_close_equals_adj_close": bool(np.array_equal(bars_close, bars_adj)),
        "min_close": float(np.min(bars_close)),
        "n_close_at_or_below_0_05": int((bars_close <= 0.05).sum()),
        "replay_close_max_abs_diff_after_rounding": replay_close_diff,
        "replay_open_max_abs_diff_after_rounding": replay_open_diff,
        "generator_price_source": "bars.close (2-decimal rounded by _rebuild_from_prices)",
        "feature_price_source": "bars.adj_close (equals close in this synthetic market)",
    }
    summary: dict[str, Any] = {
        "diagnostic": "P1.2 C2 interaction vs phase2 nonlinear generator cross-section scope",
        "seed": int(seed),
        "scenario": scenario,
        "strength": float(strength),
        "period": {
            "warmup_start": str(cfg["warmup_start"]),
            "signal_start": str(cfg["signal_start"]),
            "dev_end": str(cfg["dev_end"]),
            "data_end": str(cfg["data_end"]),
        },
        "n_signal_dates": int(len(per_date)),
        "date_range": [per_date["signal_date"].iloc[0], per_date["signal_date"].iloc[-1]],
        "dgp_universe_size": int(len(symbols)),
        "n_active_members_min": int(per_date["n_active_members"].min()),
        "n_active_members_max": int(per_date["n_active_members"].max()),
        "n_eligible_min": int(per_date["n_eligible"].min()),
        "n_eligible_max": int(per_date["n_eligible"].max()),
        "n_eligible_not_member_max": int(per_date["n_eligible_not_member"].max()),
        "n_members_not_eligible_max": int(per_date["n_members_not_eligible"].max()),
        "price_precision": price_precision,
        "metrics": {
            "pearson_min": float(per_date["pearson"].min()),
            "pearson_mean": float(per_date["pearson"].mean()),
            "pearson_max": float(per_date["pearson"].max()),
            "spearman_min": float(per_date["spearman"].min()),
            "spearman_mean": float(per_date["spearman"].mean()),
            "spearman_max": float(per_date["spearman"].max()),
            "top30_overlap_min": int(per_date["top30_overlap"].min()),
            "top30_overlap_mean": float(per_date["top30_overlap"].mean()),
            "top30_overlap_max": int(per_date["top30_overlap"].max()),
            "n_dates_top30_overlap_below_30": int((per_date["top30_overlap"] < 30).sum()),
            "max_abs_diff_max": float(per_date["max_abs_diff"].max()),
            "max_abs_diff_mean": float(per_date["max_abs_diff"].mean()),
            "mean_abs_diff_max": float(per_date["mean_abs_diff"].max()),
            "mean_abs_diff_mean": float(per_date["mean_abs_diff"].mean()),
            "opposite_sign_count_mean": float(per_date["opposite_sign_count"].mean()),
            "opposite_sign_count_max": int(per_date["opposite_sign_count"].max()),
            "pool60_recompute_vs_c2_max_abs": float(per_date["pool60_recompute_vs_c2_max_abs"].max()),
        },
        "worst_date": {
            "signal_date": worst_date.strftime("%Y-%m-%d"),
            "pearson": float(worst_row["pearson"]),
            "spearman": float(worst_row["spearman"]),
            "top30_overlap": int(worst_row["top30_overlap"]),
            "max_abs_diff": float(worst_row["max_abs_diff"]),
            "mean_abs_diff": float(worst_row["mean_abs_diff"]),
            "opposite_sign_count": int(worst_row["opposite_sign_count"]),
            "n_active_members": int(worst_row["n_active_members"]),
            "n_eligible": int(worst_row["n_eligible"]),
        },
        "non_member_symbols_worst_date": sorted(set(symbols) - snap["active"]),
        "notes": [
            "Generator latent drift is scored over all 64 simulated securities; C2/model features use the eligible universe rows (60 active members here).",
            "Recomputing the same nonlinear formula on the 60-security pool reproduces C2 exactly (pool60_recompute_vs_c2_max_abs ~ 0), so the gap is cross-section scope, not the feature definition.",
            "The diagnostic is descriptive and does not feed latent drift or future returns into C2.",
        ],
    }
    return per_date, symbol_example, summary


# ---------------------------------------------------------------------------
# Guarded artifact writing
# ---------------------------------------------------------------------------
def _write_guarded(path: Path, text: str) -> str:
    """Write only when absent; identical existing content is a no-op."""

    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        existing = path.read_text(encoding="utf-8")
        if existing == text:
            return "unchanged"
        raise RuntimeError(
            f"refusing to overwrite existing different artifact: {path}; "
            "move or rename it explicitly (no bulk delete) and re-run"
        )
    path.write_text(text, encoding="utf-8", newline="")
    return "written"


def _csv_text(frame: pd.DataFrame) -> str:
    return frame.to_csv(index=False, lineterminator="\n")


def _json_text(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"


def write_artifacts(
    out_dir: Path,
    hand: pd.DataFrame,
    per_date: pd.DataFrame,
    symbol_example: pd.DataFrame,
    summary: dict[str, Any],
) -> dict[str, str]:
    """Write the four evidence files without overwriting differing content."""

    outputs = {
        "p1_2_hand_example.csv": _csv_text(hand),
        "p1_2_scope_diagnostic.csv": _csv_text(per_date),
        "p1_2_scope_symbol_example.csv": _csv_text(symbol_example),
        "p1_2_scope_diagnostic.json": _json_text(summary),
    }
    results: dict[str, str] = {}
    for name, text in outputs.items():
        results[name] = _write_guarded(out_dir / name, text)
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--output-dir", default=str(DEFAULT_OUT))
    parser.add_argument("--seed", type=int, default=501)
    parser.add_argument("--strength", type=float, default=0.02)
    args = parser.parse_args(argv)

    out_dir = Path(args.output_dir)
    hand = build_hand_example()
    cfg = diagnostic_config()
    per_date, symbol_example, summary = run_scope_diagnostic(
        cfg, seed=int(args.seed), strength=float(args.strength)
    )
    results = write_artifacts(out_dir, hand, per_date, symbol_example, summary)
    print("hand rows:", len(hand), "groups:", hand["example"].nunique())
    print("scope dates:", len(per_date), "range:", summary["date_range"])
    print("metrics:", json.dumps(summary["metrics"], ensure_ascii=False))
    print("worst:", json.dumps(summary["worst_date"], ensure_ascii=False))
    print("price replays:", json.dumps(summary["price_precision"], ensure_ascii=False))
    for name, status in results.items():
        print(f"{status}: {out_dir / name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
