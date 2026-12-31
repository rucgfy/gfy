"""Extract headline synthetic v2 numbers from analysis tables for reporting."""
from __future__ import annotations
import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
TAB = ROOT / "reports" / "synthetic_v2" / "tables"


def _read(name: str) -> pd.DataFrame:
    p = TAB / name
    return pd.read_csv(p, keep_default_na=False) if p.exists() else pd.DataFrame()


def main() -> int:
    out = {}
    icm = _read("v2_formal_condition_ic_means.csv")
    if not icm.empty:
        for c in ["strength", "n_seeds", "ic_B", "ic_C", "ic_D", "ic_C2", "ic_D_minus_C", "ic_C2_minus_C", "ic_D_minus_C2"]:
            if c in icm.columns:
                icm[c] = pd.to_numeric(icm[c], errors="coerce")
        out["condition_ic_means"] = icm.to_dict("records")
    ps = _read("v2_formal_power_summary.csv")
    if not ps.empty:
        for c in ["strength", "n_seeds", "positive_reject_rate", "positive_reject_wilson_low", "positive_reject_wilson_high", "negative_reject_rate", "zero_value_reject_rate", "contains_zero_rate", "mean_seed_estimate", "mean_ci_width", "is_primary", "is_c2_contrast"]:
            if c in ps.columns:
                if c in ("is_primary", "is_c2_contrast"):
                    ps[c] = ps[c].astype(str).str.lower() == "true"
                elif c not in ("condition", "endpoint", "scenario"):
                    ps[c] = pd.to_numeric(ps[c], errors="coerce")
        out["power_primary"] = ps.loc[ps["is_primary"]].to_dict("records")
        out["power_all"] = ps.to_dict("records")
    c2 = _read("v2_formal_c2_contrasts.csv")
    if not c2.empty:
        for c in ["block_len", "strength", "n_seeds", "mean_seed_estimate", "positive_reject_rate", "positive_reject_wilson_low", "positive_reject_wilson_high", "negative_reject_rate", "zero_value_reject_rate", "contains_zero_rate"]:
            if c in c2.columns:
                c2[c] = pd.to_numeric(c2[c], errors="coerce")
        out["c2_contrasts_L6"] = c2.loc[c2["block_len"] == 6].to_dict("records")
    st = _read("v2_formal_seed_level_tests.csv")
    if not st.empty:
        for c in ["strength", "n_seeds", "seed_mean", "seed_sd", "seed_se", "t_ci_low", "t_ci_high", "p_two_sided"]:
            if c in st.columns:
                st[c] = pd.to_numeric(st[c], errors="coerce")
        eps = ["ic_D_minus_C", "ic_C2_minus_C", "ic_D_minus_C2", "ret_D_minus_C", "ret_C2_minus_C", "ret_D_minus_C2", "ret_C_minus_A", "ret_D_minus_A"]
        out["seed_level_key_endpoints"] = st.loc[st["endpoint"].isin(eps)].to_dict("records")
    rs = _read("v2_formal_reference_sensitivity.csv")
    if not rs.empty:
        for c in ["block_len", "n_eval", "n_ref", "reference_mean", "reference_mc_se", "reference_t_ci_low", "reference_t_ci_high", "contains_reference_ci_share", "intersects_reference_ci_share", "contains_reference_point_share", "reference_precision_adequate", "eval_mean_ci_width"]:
            if c in rs.columns:
                rs[c] = pd.to_numeric(rs[c], errors="coerce")
        out["reference_L6"] = rs.loc[rs["block_len"] == 6].to_dict("records")
    nd = _read("v2_formal_condition_endpoint_summary.csv")
    if not nd.empty:
        for c in ["block_len", "strength", "n_seeds", "zero_value_reject_count", "zero_value_reject_rate", "positive_reject_rate", "negative_reject_rate", "contains_zero_rate", "mean_seed_estimate", "zero_value_reject_wilson_low", "zero_value_reject_wilson_high"]:
            if c in nd.columns:
                nd[c] = pd.to_numeric(nd[c], errors="coerce")
        out["null_L6"] = nd.loc[(nd["scenario"] == "null") & (nd["block_len"] == 6)].to_dict("records")
    sm = _read("v2_formal_strategy_metrics.csv")
    if not sm.empty:
        out["strategy_metrics"] = sm.to_dict("records")
    ptf = _read("v2_formal_pair_turnover_fees.csv")
    if not ptf.empty:
        out["pair_turnover_fees"] = ptf.to_dict("records")
    dest = TAB / "v2_formal_key_results.json"
    dest.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")
    print("wrote", dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
