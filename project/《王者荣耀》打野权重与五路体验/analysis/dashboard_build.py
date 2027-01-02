from pathlib import Path
import json, csv
BASE=Path(__file__).resolve().parent
def read(name):
    with (BASE/'results'/(name+'.csv')).open(encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))
roles=['对抗路','打野','中路','发育路','游走']
events={'全部':'跨期合计 · 五个赛期','27年春季前3天':'2027 春季赛前 3 天','26年三项':'2026 年三项合计','26年总决赛':'2026 年度总决赛','26年夏季赛':'2026 夏季赛','26年春季赛':'2026 春季赛','25年总决赛':'2025 年度总决赛','前四项':'2025 年度总决赛及 2026 三项'}
entries=read('roles')
coverage=read('coverage')
interval=read('interval')
metadata={}
for i,(key,label) in enumerate(events.items()):
    group=[r for r in entries if r['组别']==key]
    assert [r['分路'] for r in group]==roles
    group_coverage=[r for r in coverage if r['赛事']==key or key=='全部' or key=='26年三项' and r['赛事'].startswith('26年') or key=='前四项' and not r['赛事'].startswith('27年')]
    cnt,raw,series=[sum(int(r[k]) for r in group_coverage) for k in ['有效','采集','计入系列赛']]
    assert cnt==int(group[0]['小局数'])
    assert abs(sum(float(r['经济差权重']) for r in group)-100)<1e-5
    markers=sum(int(r['胜方MVP']) for r in group)
    ci=next(([float(r['百分位025']),float(r['百分位975'])] for r in interval if r['组别']==key),None)
    values=[[float(r[c]) for c in ['经济差权重','平均经济占比','输出比','承伤比','参团率','局均对位差','中位差']]+[int(r['胜方MVP'])*100/markers] for r in group]
    metadata[key]={'title':label,'n':cnt,'raw':raw,'series':series,'kp':int(group[0]['参团有效队局']),'ci':ci,'v':values,'markers':markers}
peak=read('peak')
matrix={}
for r in peak:
    bucket=matrix.setdefault(r['日期'],{}).setdefault(r['分类'],[])
    assert roles[len(bucket)]==r['组别']
    bucket.append([float(r[c]) for c in ['分均经济','参团率','输出比','承伤比','英雄ID个数']])
assert all(len(b)==5 for a in matrix.values() for b in a.values())
diff=[float(r['相对发育路高百分之']) for r in read('sensitivity')]
data={'events':metadata,'roles':roles,'peak':matrix,'limits':[min(diff),max(diff)]}

margin = {}
for row in read('margin_summary'):
    width = row['档宽']
    subset = [t for t in read('margin_bins') if t['档宽'] == width]
    assert len(subset)==4
    assert sum(int(t['领先局数'])+int(t['落后局数']) for t in subset) == metadata['全部']['n']
    margin[width] = {'bins':[[int(t[k]) for k in ['领先命中','领先局数','落后命中','落后局数']] for t in subset],
                     'ci':[float(row[k]) for k in ['区间下限','区间上限']]}
data['margin'] = margin
html="""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>《王者荣耀》五路数据对照 · 高福玉</title>
<style>
:root{--ink:#15314b;--teal:#006d65;--red:#af4729;--line:#cad6d8;--muted:#486173;--light:#eef4f5;--shade:#6d899f}
*{box-sizing:border-box}body{margin:0;background:#f5f6f3;color:var(--ink);font:15px/1.65 "Microsoft YaHei","PingFang SC",system-ui,sans-serif;font-variant-numeric:tabular-nums}
main{max-width:1090px;margin:auto;padding:26px 42px 34px;background:#fff;min-height:100vh;border-top:5px solid var(--ink)}
.mast,header,footer,.head,.controls,.scale,.bottom{display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap}
.mast{font-size:13px;letter-spacing:1px;color:var(--muted);border-bottom:1px solid var(--line);padding-bottom:12px}
.mast b,.tag{color:var(--teal)}h1,h2,h3,p{margin:0}h1{font:700 clamp(24px,3.25vw,38px)/1.35 "Noto Serif SC","STSong","SimSun",serif;margin:18px 0 6px -.45em}
h2{font-size:21px;line-height:1.5;font-weight:700}header{margin-bottom:24px}header p{color:var(--muted)}section{padding:19px 0 26px;border-top:2px solid var(--ink)}.tag{font-weight:bold;font-size:14px;margin-right:12px;vertical-align:2px}
label{font-size:13px;color:var(--muted)}select,button{font:inherit;color:var(--ink);background:white;border:1px solid #afc1ca;border-radius:4px;padding:7px 10px;max-width:100%;cursor:pointer}select{font-size:14px;margin-left:6px}button{font-size:13px}button:hover,select:hover{background:var(--light)}button[aria-pressed="true"]{background:var(--ink);color:white;border-color:var(--ink)}:focus-visible{outline:3px solid #ce7d21;outline-offset:3px}
#tabs{display:flex;flex-wrap:wrap;gap:6px;margin:18px 0 12px}
#sample,.small,footer{font-size:13px;color:var(--muted)}.figure{display:grid;grid-template-columns:1.8fr 1fr;gap:30px;margin:16px 0 12px;align-items:center}
.row{display:grid;grid-template-columns:58px 1fr 80px;align-items:center;gap:10px;min-height:40px}.row b:last-child{text-align:right}.track{height:14px;background:#edf2f4;position:relative}.track i{display:block;width:var(--w);height:100%;background:currentColor}
.axis{margin:0 90px 0 68px;display:flex;justify-content:space-between;color:var(--muted);font:12px Arial,sans-serif}
.J{color:var(--teal)}.F{color:var(--red)}.N .track{color:var(--shade)}
aside{padding:4px 0 4px 22px;border-left:2px solid var(--line)}.big{display:block;font:700 36px/1.3 Arial,sans-serif;margin:4px 0}.unit{font:14px "Microsoft YaHei",sans-serif;margin-left:5px}aside p{font-size:14px}.tip{margin-top:9px;color:var(--muted);font-size:13px}
.explain{background:#f1f5f5;padding:11px 15px;border-left:3px solid var(--teal);font-size:14px}
table{border-collapse:collapse;width:100%;margin:14px 0;font-size:14px;text-align:right}th,td{padding:7px 11px;border-bottom:1px solid #dae2e6}th{background:#edf3f5;font-size:13px;font-weight:600}tr>:first-child{text-align:left}tr.J,tr.F{font-weight:700}.controls{gap:8px}.bottom{font-size:14px;display:block}.bottom p{margin:6px 0}.hl{color:var(--teal)}footer{border-top:1px solid var(--line);padding-top:13px}#peakMethod{margin-top:8px}.quiet{color:var(--muted)}
@media(max-width:760px){main{padding:17px 19px}header{margin-bottom:18px}.figure{grid-template-columns:1fr;gap:15px}aside{padding-left:13px}.big{font-size:30px}.row{grid-template-columns:49px 1fr 72px;gap:6px;min-height:36px}.axis{margin:0 78px 0 55px}#tabs{display:grid;grid-template-columns:repeat(4,1fr);gap:5px}button{font-size:12px;padding:7px 1px}table{font-size:12.5px}th,td{padding:6px 3px}th{font-size:12px}.controls{gap:6px;justify-content:start}.controls label{display:flex;align-items:center}select{padding:7px 3px;margin-left:3px}.mast{gap:5px;letter-spacing:0}.head{gap:9px}h2{font-size:19px}header p{font-size:14px}}
@media(max-width:390px){main{padding:12px}table{font-size:11px}td,th{padding:6px 2px}#tabs{grid-template-columns:repeat(3,1fr)}}
@page{size:A4;margin:12mm}@media print{*{print-color-adjust:exact;-webkit-print-color-adjust:exact}main{padding:0;border:0}.figure{grid-template-columns:1.6fr 1fr;gap:16px}.row{min-height:31px}.big{font-size:26px}body{font-size:12px}.mast,header,section,.bottom{margin-bottom:6px}section{padding:10px 0}h1{font-size:24px;margin-top:8px}h2{font-size:17px}#tabs{display:none}table{margin:8px 0;font-size:12px}td,th{padding:4px}select{appearance:none;border:0;padding:0}.small,footer,aside p,.explain,.bottom{font-size:11px}.tip{font-size:11px}aside{padding-left:10px}}
.duo{display:grid;grid-template-columns:1fr 1fr;gap:16px;margin:17px 0 12px}.duo>div{border-left:3px solid var(--shade);padding-left:17px}.duo>div+div{border-color:var(--teal)}.duo strong{display:block;font-size:30px;color:var(--teal);line-height:1.5}.duo>div:first-child strong{color:var(--ink)}.duo small{font-size:13px}.duo .pair{font-size:14px;color:var(--muted)}.strata td span{color:var(--muted);font-size:13px;margin-left:.8em}.strata td:first-child{white-space:nowrap}
@media(max-width:650px){.duo{gap:8px}.duo>div{padding-left:8px}.duo .pair,.duo small{font-size:12px}.duo strong{font-size:24px}.strata td span{display:block;margin:0;font-size:11px}.strata th,.strata td{font-size:12px;padding:5px 2px}#tabs button{line-height:1.4}}
@media print{section{break-inside:avoid}.duo strong{font-size:20px}}
</style></head><body>
<main><div class="mast"><b>高福玉　个人研究</b><span>数据截至 2027.01.01</span></div>
<header><div><h1>《王者荣耀》五路数据对照</h1><p>从终局经济差、队内资源与团战分工，比较各位置在不同赛期的表现。</p></div></header>
<section aria-labelledby="part1"><div class="head"><h2 id="part1"><span class="tag">01</span>KPL 职业赛</h2><label>赛期 <select id="event"></select></label></div>
<div id="tabs" role="group" aria-label="比较指标"></div>
<div id="stats" aria-live="polite"><div id="sample"></div><div class="figure"><div id="chart"></div><aside id="verdict"></aside></div><p id="explain" class="explain"></p></div>
<p class="small" style="margin-top:10px">每个小局含两支队伍，计为两个队局。仅纳入双方五路各一人的战报。跨期合计包括 2025 年度总决赛、2026 春季赛、夏季赛及年度总决赛、2027 春季赛前 3 天。各赛期阵容与版本不同。</p></section>
<section id="margin" aria-labelledby="mgTitle">
<div class="head"><h2 id="mgTitle"><span class="tag">02</span>打野发育与控龙</h2><label>分档界线<select id="width"><option value="5">5% / 10% / 15%</option><option value="4">4% / 8% / 12%</option><option value="6">6% / 12% / 18%</option></select></label></div>
<p class="small">固定使用全部 1,534 局的胜方，与上面的赛期选择独立。按胜方打野是否比对位更富分组，统计两种暗影目标的击杀数都高于对手的比例。分母是该组的全部胜局。</p>
<div class="duo" aria-live="polite"><div id="raw"></div><div id="balanced"></div></div>
<table class="strata"><thead><tr><th scope="col">团队净差率</th><th scope="col">打野领先</th><th scope="col">打野落后</th><th scope="col">共同权重</th></tr></thead><tbody id="byMargin"></tbody></table>
<p id="restrictions" class="explain" aria-live="polite"></p>
<p class="small" style="margin-top:10px">团队净差率为胜方减负方金币除以双方均值，首档含胜方总经济落后的 32 局。两组都用全样本各档局数占比加权。总经济含打野经济，也可能受控龙影响，因此这里只检查统计口径对结果的影响。</p>
</section>
<section aria-labelledby="part2"><div class="head"><h2 id="part2"><span class="tag">03</span>巅峰千强英雄分组</h2><div class="controls"><label>日期<select id="date"></select></label><label>分组<select id="mode"></select></label></div></div>
<p class="small" id="peakMethod"></p><div aria-live="polite"><table><thead><tr><th scope="col">标签</th><th scope="col">英雄数</th><th scope="col">分均经济</th><th scope="col">参团率</th><th scope="col">输出比</th><th scope="col">承伤比</th></tr></thead><tbody id="hero"></tbody></table><div class="bottom" id="peakNote"></div></div></section>
<footer><span>来源　腾讯 KPL 公开战报、第三方天元之弈数据站</span><span>职业赛与英雄标签统计独立展示</span></footer>
</main>
<script>
'use strict';
const D=__DATA__, E=id=>document.getElementById(id), fmt=(n,d=2)=>Number(n).toLocaleString('zh-CN',{minimumFractionDigits:d,maximumFractionDigits:d}), signed=v=>(v>0?'+':v<0?'−':'')+fmt(Math.abs(v)), col=i=>i===1?'J':i===3?'F':'N';
const metrics=[
 ['经济差权重',30,'将各局胜方减负方的同位置金币差相加，再除以同期所有小局的团队金币差之和。差额保留负值。经济差权重只描述终局差额的分布，不能解释为胜率贡献。'],
 ['经济占比',30,'每位选手终局经济占本队五人总经济的比例，再对所有队局等权平均。'],
 ['输出占比',40,'每位选手对敌方英雄造成的伤害占本队对英雄总伤害的比例，再对队局等权平均。'],
 ['承伤占比',40,'每位选手承受的敌方英雄伤害占本队承受英雄伤害总量的比例，再对队局等权平均。'],
 ['参团率',100,'每位选手的击杀与助攻之和除以团队击杀数，再对有击杀的队局等权平均。一次击杀可有多名参与者，五路参团率不相加。'],
 ['局均对位差',2500,'每局胜方该路选手终局金币减去负方同位置选手金币，对全部有效小局求算术平均。'],
 ['对位差中位数',2500,'将各局胜方减负方的同位置终局金币差排序后取中位数，较少受极端对局影响。'],
 ['胜方 MVP 占比',60,'按腾讯战报的胜方 MVP 标记，计算每路获评次数占全部胜方标记次数的比例。部分战报缺少标记。']
];
let mi=0;const eventEl=E('event');
for(const [key,g] of Object.entries(D.events))eventEl.add(new Option(g.title,key));
const buttons=metrics.map(([m],i)=>{const b=document.createElement('button');b.type='button';b.textContent=m;b.onclick=()=>{mi=i;draw()};E('tabs').append(b);return b});
function draw(){
 const key=eventEl.value,g=D.events[key],vals=g.v.map(r=>r[mi]),[m,axis,definition]=metrics[mi],cash=mi===5||mi===6,unit=cash?' 金':'%',gap=vals[1]-vals[3];
 buttons.forEach((b,i)=>b.setAttribute('aria-pressed',String(i===mi)));
 const max=Math.max(axis,Math.ceil(Math.max(...vals)/10)*10),active=mi===4?'　参团有效 '+fmt(g.kp,0)+' 队局':mi===7?'　胜方 MVP 标记 '+fmt(g.markers,0)+' 次':'';
 E('sample').innerHTML='<b>'+m+'</b>　'+g.series+' 场系列赛　'+fmt(g.n,0)+' 个有效小局 / '+fmt(g.raw,0)+' 个原始小局'+active+(key==='27年春季前3天'?'　仅覆盖 2026.12.30 至 2027.01.01':'');
 E('chart').innerHTML=vals.map((v,i)=>'<div class="row '+col(i)+'"><b>'+D.roles[i]+'</b><span class="track"><i style="--w:'+(100*v/max)+'%"></i></span><b>'+fmt(v)+unit+'</b></div>').join('')+'<div aria-hidden="true" class="axis"><span>0</span><span>'+fmt(max/2,0)+unit+'</span><span>'+fmt(max,0)+unit+'</span></div>';
 let txt='';
 if(mi===0&&g.ci){const [l,h]=g.ci;txt='按系列赛重抽 5,000 次，差值的 95% 百分位区间为 '+signed(l)+' 至 '+signed(h)+' 个百分点。'+(l<=0&&h>=0?'区间跨过零，暂不能判定两路差距的方向。':'该区间未覆盖零，仍需区分赛期与对手组成。')}
 else if(key==='27年春季前3天')txt='当前只有 9 场系列赛，少数比赛就能影响排序。';
 else txt='终局数据同时受英雄、时长与团队表现影响。该差值不代表某一位置能独立决定胜负。';
 E('verdict').innerHTML='<b>打野减发育路</b><span class="big '+(gap>=0?'J':'F')+'">'+signed(gap)+'<span class="unit">'+(cash?'金':'个百分点')+'</span></span><p>'+m+'最高的是'+D.roles[vals.indexOf(Math.max(...vals))]+'。</p><div class="tip">'+txt+'</div>';
 E('explain').textContent=definition;
}
eventEl.onchange=draw;draw();
const dates=Object.keys(D.peak).sort().reverse(),criteria={'单标签':'仅保留单分路标签英雄，按登场率加权。','首标签':'多标签英雄归入首个标签，按登场率加权。','均分':'将多标签英雄的登场率权重均分给各标签。同一英雄可出现在多行。','单标签等权':'仅保留单分路标签英雄，每名英雄权重相同。'};
dates.forEach(s=>E('date').add(new Option(s,s)));Object.keys(criteria).forEach(s=>E('mode').add(new Option(s,s)));
function secondary(){
 const day=E('date').value,method=E('mode').value,r=D.peak[day][method],v=r[1][0]-r[3][0];
 E('peakMethod').textContent=criteria[method]+' 标签来自英雄分类，无法确认每局实际分路。英雄数按 ID 统计，缺少逐局样本量。';
 E('hero').innerHTML=r.map((x,i)=>'<tr class="'+col(i)+'"><td>'+D.roles[i]+'</td><td>'+x[4]+'</td><td>'+fmt(x[0])+'</td>'+x.slice(1,4).map(z=>'<td>'+fmt(z,1)+'%</td>').join('')+'</tr>').join('');
 E('peakNote').innerHTML='<p><b class="hl">打野标签组每分钟多 '+fmt(v)+' 金</b>，比发育路标签组高 '+fmt(100*v/r[3][0])+'%。3 个查询日期、4 种分类口径下的相对差值为 '+fmt(D.limits[0])+'% 至 '+fmt(D.limits[1])+'%。</p><p class="small">这 12 种计算共享原始记录，仅用于检查分类方式对结果的影响。分均经济衡量获取金币的速度，不能替代实际对位经济差或胜率，也不代表普通排位。</p>';
}
E('date').onchange=secondary;E('mode').onchange=secondary;secondary();
function showMargins(){
 const w=Number(E('width').value), {bins,ci}=D.margin[w], total=bins.reduce((s,[,a,,b])=>s+a+b,0);
 const part=j=>bins.reduce((s,t)=>s+t[j],0);
 const raw=j=>100*part(j)/part(j+1);
 const common=j=>100*bins.reduce((s,t)=>s+(t[1]+t[3])*t[j]/t[j+1],0)/total;
 function block(el,title,rate){
   const first=rate(0), second=rate(2);
   E(el).innerHTML='<b>'+title+'</b><strong>'+signed(first-second)+' <small>个百分点</small></strong><div class="pair">领先组 '+fmt(first)+'%<br>落后组 '+fmt(second)+'%</div>';
 }
 block('raw','原始差值',raw);block('balanced','统一权重后的差值',common);
 const cell=(x,n)=>'<td>'+fmt(100*x/n)+'%<span>'+x+' / '+n+'</span></td>';
 const label=['低于 '+w+'%',w+'% 至不足 '+w*2+'%',w*2+'% 至不足 '+w*3+'%','至少 '+w*3+'%'];
 E('byMargin').innerHTML=bins.map(([x,a,y,b],i)=>'<tr><td>'+label[i]+'</td>'+cell(x,a)+cell(y,b)+'<td>'+fmt(100*(a+b)/total)+'%</td></tr>').join('');
 E('restrictions').textContent='最高档在打野领先组占 '+fmt(100*bins[3][1]/part(1))+'%，在落后组占 '+fmt(100*bins[3][3]/part(3))+'%。按赛期分层重抽系列赛 5,000 次，统一权重后的差值区间（95%）为 '+signed(ci[0])+' 至 '+signed(ci[1])+' 个百分点。区间跨零，差异方向不稳定。';
}
E('width').onchange=showMargins;showMargins();
</script></body></html>"""
dst=BASE.parent/'dashboard.html'
dst.write_text(html.replace('__DATA__',json.dumps(data,ensure_ascii=False,separators=(',',':'))),encoding='utf-8',newline='\n')
print(dst, dst.stat().st_size)
