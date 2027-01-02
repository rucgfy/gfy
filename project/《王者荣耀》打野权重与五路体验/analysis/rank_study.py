"""Summarise three QQ high-ladder hero snapshots from tianyuanzhiyi.com. Uses only public fields. Dates may overlap."""
from pathlib import Path
import json,csv,urllib.request,time
from statistics import mean
BASE=Path(__file__).resolve().parent
D=BASE/'ranksearch'
OUT=BASE/'results'
ROLES=['对抗路','打野','中路','发育路','游走']
DAYS=['2026-12-29','2026-12-30','2026-12-31']
def export(fn,out):
    OUT.mkdir(exist_ok=True)
    with (OUT/f'{fn}.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=out[0]);w.writeheader();w.writerows(out)
def run():
    D.mkdir(exist_ok=True)
    overview=[]; tall=[]; cens=[]
    for day in DAYS:
        file=D/(day+'peak.json')
        if not file.exists():
            time.sleep(1)
            endpoint=f'https://tianyuanzhiyi.com/api/herostats?date={day}&gameMode=5'
            with urllib.request.urlopen(endpoint,timeout=20) as r: body=r.read()
            assert isinstance(json.loads(body),list)
            file.write_bytes(body)
        rows=json.loads(file.read_bytes())
        assert len(set(r['heroId'] for r in rows))==len(rows)>0
        assert all(set(r['roles'].split('/'))<=set(ROLES) for r in rows)
        for method in ['单标签','首标签','均分','单标签等权']:
            for role in ROLES:
                group=[]
                for r in rows:
                    t=r['roles'].split('/')
                    if role not in t:continue
                    if method.startswith('单标签') and len(t)>1:continue
                    if method=='首标签' and role!=t[0]:continue
                    wt=1.0 if method=='单标签等权' else r['pickRate']/(len(t) if method=='均分' else 1)
                    group.append((r,wt))
                def m(k):
                    return sum(r[k]*w for r,w in group)/sum(w for r,w in group)
                overview.append(dict(日期=day,分类=method,组别=role,英雄ID个数=len(group),分均经济=m('avgEconomyPerMinute'),参团率=100*m('avgJoinGamePercent'),输出比=100*m('avgTotalHurtHeroCntPercent'),承伤比=100*m('avgTotalBeHurtedCntPercent'),对建筑伤害=m('avgDamageToBuildings'),分均伤害=m('avgDamagePerMinute')))
            subset=overview[-5:]
            a,b=(subset[i]['分均经济'] for i in (1,3))
            tall.append(dict(日期=day,分类=method,打野=a,发育路=b,打野多出=a-b,相对发育路高百分之=(a/b-1)*100))
        one=[r for r in rows if '/' not in r['roles']]
        cens.append(dict(日期=day,英雄ID=len(rows),单标签ID=len(one),多标签ID=len(rows)-len(one),单标签占登场率总和=100*sum(r['pickRate'] for r in one)/sum(r['pickRate'] for r in rows)))
    export('peak',overview);export('sensitivity',tall);export('peak_coverage',cens)
if __name__=='__main__':run()
