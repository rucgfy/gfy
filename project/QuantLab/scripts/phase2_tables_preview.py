import pandas as pd, json, numpy as np
pd.set_option('display.width', 240)
r = pd.read_csv('runs/phase2_calibration/rejection_rates.csv', keep_default_na=False)
num = ['block_len','n_seeds','reject_rate','coverage','reject_rate_wilson_low','reject_rate_wilson_high','coverage_wilson_low','coverage_wilson_high','positive_reject_rate','mean_estimate_across_seeds','mean_ci_width']
for c in num: r[c] = pd.to_numeric(r[c], errors='coerce')
def pct(x): return f'{x*100:.1f}%'
def row_md(vals): return '| ' + ' | '.join(str(v) for v in vals) + ' |'
print('NULL L6 TABLE')
print(row_md(['Endpoint','FPR','FPR Wilson 95%','Coverage','Coverage Wilson 95%','Mean est.','Mean CI width']))
print('|---|---|---|---|---|---|---|')
for ep in ['ic_D_minus_C','ret_D_minus_C','ic_B','ic_C','ic_D','ret_B_minus_A','ret_C_minus_A','ret_D_minus_A']:
    q = r[(r.scenario=='null') & (r.endpoint==ep) & (r.block_len==6)].iloc[0]
    print(row_md([ep, pct(q.reject_rate), f'[{q.reject_rate_wilson_low*100:.1f}%, {q.reject_rate_wilson_high*100:.1f}%]', pct(q.coverage), f'[{q.coverage_wilson_low*100:.1f}%, {q.coverage_wilson_high*100:.1f}%]', f'{q.mean_estimate_across_seeds:.5f}', f'{q.mean_ci_width:.5f}']))
print()
print('NULL BLOCK TABLE')
for ep in ['ic_D_minus_C','ret_D_minus_C','ret_C_minus_A','ret_B_minus_A']:
    q = r[(r.scenario=='null') & (r.endpoint==ep)].sort_values('block_len')
    print(ep, '; '.join(f"L{int(z.block_len)}: FPR {z.reject_rate*100:.0f}% / cov {z.coverage*100:.0f}%" for z in q.itertuples()))
print()
print('POWER L6 TABLE')
print(row_md(['Scenario','Endpoint','Reject (two-sided)','Positive reject','Mean est.','Mean CI width']))
print('|---|---|---|---|---|---|')
specs = [('linear',['ic_C','ret_C_minus_A','ic_D_minus_C','ret_D_minus_C','ic_D','ret_D_minus_A','ic_B','ret_B_minus_A']), ('nonlinear',['ic_D_minus_C','ret_D_minus_C','ret_D_minus_A','ic_D','ic_C','ret_C_minus_A','ic_B','ret_B_minus_A'])]
for sc, eps in specs:
    for ep in eps:
        q = r[(r.scenario==sc) & (r.endpoint==ep) & (r.block_len==6)].iloc[0]
        print(row_md([sc, ep, pct(q.reject_rate), pct(q.positive_reject_rate), f'{q.mean_estimate_across_seeds:.5f}', f'{q.mean_ci_width:.5f}']))
print()
print('POWER BLOCK KEY')
for sc, ep in [('linear','ic_C'),('linear','ret_C_minus_A'),('linear','ic_D_minus_C'),('nonlinear','ic_D_minus_C'),('nonlinear','ret_D_minus_C'),('nonlinear','ret_C_minus_A')]:
    q = r[(r.scenario==sc) & (r.endpoint==ep)].sort_values('block_len')
    print(sc, ep, '; '.join(f"L{int(z.block_len)}: rej {z.reject_rate*100:.0f}% / pos {z.positive_reject_rate*100:.0f}%" for z in q.itertuples()))
print()
print('MINVAR PAIRS')
p = pd.read_csv('runs/phase2_minvar/vol_pairs.csv')
print(row_md(['Pair','Mean diff (pp)','t 95% CI (pp)','p (two)','p (one-sided reduction)','neg/50','Pooled block 95% CI (pp)']))
print('|---|---:|---|---:|---:|---:|---|')
for z in p.itertuples():
    print(row_md([z.pair, f'{z.mean_diff_ann_vol*100:+.3f}', f'[{z.t_ci_low*100:+.3f}, {z.t_ci_high*100:+.3f}]', f'{z.p_two_sided:.2e}', ('-' if pd.isna(z.p_one_sided_reduction) else f'{z.p_one_sided_reduction:.2e}'), f'{int(z.negative_count)}/50', f'[{z.pooled_block_bootstrap_low*100:+.3f}, {z.pooled_block_bootstrap_high*100:+.3f}]']))
print()
print('MINVAR STRATEGY')
seed = pd.read_csv('runs/phase2_minvar/seed_metrics.csv')
sm = pd.read_csv('runs/phase2_minvar/strategy_metrics.csv')
for sid in ['A_equal_weight','D_lightgbm','E1_inverse_vol','E2_min_variance']:
    vol = seed[f'vol_{sid}'].mean()*100
    def m(metric):
        x = sm[(sm.metric==metric)&(sm.strategy_id==sid)]['mean']
        return float(x.iloc[0]) if not x.empty else float('nan')
    print(row_md([sid, f'{vol:.2f}%', f'{m("annualized_return")*100:.2f}%', f'{m("sharpe_ratio"):.3f}', f'{m("max_drawdown")*100:.2f}%', f'{m("mean_turnover_one_way")*100:.1f}%', f'{m("total_fees"):,.0f}', f'{m("avg_cash_weight")*100:.2f}%']))
print()
print('NULL SUMMARY JSON')
s = json.load(open('runs/phase2_calibration/summary.json'))
print(json.dumps(s['calibration_verdict'], ensure_ascii=False, indent=2))
print('MINVAR SUMMARY JSON')
ms = json.load(open('runs/phase2_minvar/summary.json'))
print(json.dumps({'weight_audit': ms['weight_audit'], 'dgp': ms['dgp_diagnostics']}, ensure_ascii=False, indent=2))
