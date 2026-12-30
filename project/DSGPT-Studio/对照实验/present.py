"""Render an offline results page. No model calls."""
from html import escape
from pathlib import Path
import json,sys

names={"A":"Codex 独立","B":"DeepSeek 独立","C":"Codex 指导 DeepSeek"}
categories=dict(fees="费用取整",cash="资金边界",day="跨日持仓",dup="订单去重",invalid="输入校验",mixed="混合序列")
def build(root,comment):
    def read(file): return (root/file).read_text(encoding="utf8")
    stats=json.loads(read('results.json'))
    manifest=json.loads(read('manifest.json'))
    assert all(r['status']=='submitted' and 'hidden' in r['submissions'][-1] for r in stats.values())
    top=max(r['seconds'] for r in stats.values())
    cards=bars=sections=matrix=''
    for k,title in names.items():
        r=stats[k]
        sub=r["submissions"]
        final=sub[-1]
        width=100*r["seconds"]/top
        cards+=f"""<article class="{k}"><h3><b>{k}</b>{title}</h3>
        <p class="label">最终隐藏测试</p><strong>{final['hidden']}<small> / 24</small></strong>
        <p>公开 {final['public']}/8　·　返工 {len(sub)-1} 次　·　{r['calls']} 次调用</p>
        <hr><div>Codex <time>{r['cx']:,}</time></div><div>DeepSeek <time>{r['ds']:,}</time></div>
        <div>DS 参考费用 <time>¥ {r['ref']:.4f}</time></div></article>"""
        bars+=f'<div class="bar {k}"><b>{k}</b><div><i style="width:{width:.3f}%"></i></div><time>{r["seconds"]:.2f} 秒</time></div>'
        steps=json.loads(read(k+'/responses.json'))
        pieces=''
        for step in steps:
            activity=['规划','实现','复审'][step['role']]
            model={'A':'Codex','B':'DeepSeek'}[step['provider']]
            pieces+=f'<details><summary>{activity} · {model}　{step["seconds"]:.2f} 秒</summary><pre>{escape(step["answer"])}</pre></details>'
        sections+=f'<article class="{k}"><h3><b>{k}</b>{title}</h3>{pieces}</article>'
    for cat,label in categories.items():
        matrix+=f'<tr><td>{label}</td>'
        for k in names:
            tests=stats[k]['submissions'][-1]['cases']
            failed=[name for name,passed in tests.items() if name.startswith(cat+'_') and not passed]
            matrix+='<td>'+str(4-len(failed))+'/4'+(' · '+escape(', '.join(failed)) if failed else '')+'</td>'
        matrix+='</tr>'
    html="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>交易对账 · 三组对照实验</title><style>
*{box-sizing:border-box}body{margin:0;background:#f4f6fa;color:#19253a;font:15px/1.7 "Segoe UI","Microsoft YaHei UI",sans-serif}
main{max-width:1100px;margin:auto;padding:40px 24px 70px}header{padding:12px 0 22px}h1{font-size:clamp(26px,4vw,38px);margin:4px 0;letter-spacing:-.04em}h3,p{margin:0}
header span,.label{font-size:12px;letter-spacing:.12em;font-weight:bold;color:#6650cb}header p,article p,small,footer{color:#61708c;font-size:13px}
section{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:16px}article{border:1px solid #e3e8f0;background:white;border-radius:16px;padding:22px 24px;margin-bottom:15px}
.A{--c:#3567cf}.B{--c:#128774}.C{--c:#7947c5}b{display:inline-block;background:var(--c);border-radius:8px;font:bold 14px/29px Arial;width:29px;text-align:center;color:white;margin-right:10px}
strong{display:block;font-size:36px;font-weight:650;line-height:1.3}small{font-size:18px}.label{margin-top:18px;color:var(--c)}
hr{border:none;border-top:1px solid #ebedf4;margin:16px 0}time{font-variant-numeric:tabular-nums;font-weight:600;float:right}article>div{font-size:14px;margin-top:6px}
.bar{display:grid;grid-template-columns:40px 1fr 90px;align-items:center;margin:16px 0}.bar div,i{height:12px;border-radius:8px;background:#edf1f6}i{display:block;background:var(--c)}.bar time{text-align:right}
table{border-collapse:collapse;width:100%;margin:10px 0;font-size:14px}td,th{padding:7px;text-align:left;border-bottom:1px solid #edf1f6}
summary{cursor:pointer;color:var(--c);padding:11px 0 0}pre{background:#f6f8fb;padding:15px;white-space:pre-wrap;overflow-wrap:anywhere;font:13px/1.65 Consolas,monospace}
aside{background:#e9e6ff;border-left:4px solid #7056d6;padding:16px 20px;margin:0 0 20px;border-radius:6px 12px 12px 6px;white-space:pre-wrap}
@media(max-width:760px){section{display:block}article{padding:16px}main{padding:18px 12px}td,th{padding:5px}}
</style><main>"""
    html+=f"""<header><span>DSGPT STUDIO　/　实测 01</span><h1>模拟交易对账 · 三组对照实验</h1>
    <p>{escape(manifest['start'][:10])}　执行顺序 {' → '.join(manifest['order'])}　·　每组一次独立开发，最多返工一次</p></header>
    <aside>{escape(comment)}</aside><section>{cards}</section>
    <article><h3>开发用时</h3>{bars}<p>从规划开始到最后复审结束，含启动与公开测试，不含交卷后统一判分。耗时会受时段和服务负载影响。</p></article>
    <article><h3>隐藏测试明细</h3><table><tr><th>测试类别</th><th>A 组</th><th>B 组</th><th>C 组</th></tr>{matrix}</table>
    <p>每类 4 组。混合序列包含 4 批各 240 笔订单。每批任意一项不符，整批记为未通过。</p></article>
    <h2>查看三组提交与审查记录</h2>{sections}
    <footer>两种模型的用量分别以 token 计，含缓存输入，无法直接按相同价格换算。DeepSeek 费用是按 Flash API 高峰价计算的参考值，实际运行使用账号。单次同题比较不能推断长期表现。</footer></main></html>"""
    (root/'实验看板.html').write_text(html,encoding='utf8')
if __name__=='__main__':build(Path(sys.argv[1]),sys.argv[2])
