"""Run python jungle_analysis.py after more_collect.py. Python 3.10+, standard library only."""
from pathlib import Path
import json, csv
from collections import Counter
from statistics import mean,median
from math import isclose
BASE=Path(__file__).resolve().parent
SRC=BASE/'sources'
ROLES=['对抗路','打野','中路','发育路','游走']
IDS=['20250003','20260001','20260003','20260004','20260005']
def read(year):
    schedule=[s for s in json.loads((SRC/f'{year}.json').read_bytes())['results'] if s['status']==2 and s['start_time'][:10]<='2027-01-01']
    games=[]; rejected=[]; seen=set(); fallback=[]
    for s in schedule:
        mid=s['match_id']
        wins=Counter()
        for b in s['match_battle_video_list']:
            bid=b['battle_id']
            assert bid and bid not in seen
            seen.add(bid)
            d=json.loads((SRC/f'{bid}.json').read_bytes())['data']
            win=d['win_camp']
            assert d['battle_id']==bid and win in (1,2) and d['status']==2
            wins[d[f'camp{win}']['team_id']]+=1
            teams=[]; problems=[]
            for c in [win,3-win]:
                t=d[f'camp{c}']
                ps=[x for x in d['battle_player_list'] if x['camp']==c]
                assert (c==win)==bool(t['is_win'])
                assert len(ps)==5 and all(p['team_id']==t['team_id'] for p in ps)
                assert all(t[k]==sum(p[k] for p in ps) for k in ('gold','kill_num'))
                pos=[x.get('position_desc','') for x in ps]
                if sorted(pos)!=sorted(ROLES):problems.append(t['team_name']+' '+'、'.join(pos))
                for k in ['hurt_to_hero_total','be_hurt_by_hero_total']:
                    assert sum(p[k] for p in ps)>0
                teams.append((t, {x['position_desc']:x for x in ps}))
            meta=dict(year=year,match=mid,seq=b['battle_seq'],battle=bid,sec=d['game_duration']/1000)
            if all(sum(q.get('position_desc')=='打野' for q in d['battle_player_list'] if q['camp']==k)==1 for k in (1,2)):
                fallback.append((teams[0][1]['打野']['gold']-teams[1][1]['打野']['gold'],teams[0][0]['gold']-teams[1][0]['gold']))
            if problems:
                rejected.append(dict(**meta,reason=' / '.join(problems)));continue
            diff=[p['gold']-teams[1][1][r]['gold'] for r in ROLES for p in [teams[0][1][r]]]
            assert sum(diff)==teams[0][0]['gold']-teams[1][0]['gold']
            games.append(dict(**meta,teams=teams,diff=diff,total=sum(diff)))
        for team in ['camp1','camp2']:
            assert wins[s[team]['team_id']]==s[team]['score'],mid
    return games,rejected,len(schedule),fallback

from random import Random
from collections import defaultdict
import math
OUT=BASE/'results'
def write(fn,arr):
    OUT.mkdir(exist_ok=True)
    with (OUT/f'{fn}.csv').open('w',encoding='utf-8-sig',newline='') as f:
        w=csv.DictWriter(f,fieldnames=arr[0].keys());w.writeheader();w.writerows(arr)
labels=['25年总决赛','26年春季赛','26年夏季赛','26年总决赛','27年春季前3天']
def share(ps,r,f):
    return 100*ps[r][f]/sum(z[f] for z in ps.values())
def most(ps,r,f):
    return ps[r][f]==max(x[f] for x in ps.values())
def smite(p):
    return (p.get('SummonerAbilityInfo') or {}).get('summoner_ability_name','')=='惩击'
def kp(t,ps,r):
    return (ps[r]['kill_num']+ps[r]['assist_num'])/t['kill_num'] if t['kill_num'] else None
def avg(a):
    z=list(a);return mean(z) if z else None
def rollup(tag,gs):
    ts=[tp for q in gs for tp in q['teams']]
    obs=[]
    for j,r in enumerate(ROLES):
        ds=[g['diff'][j] for g in gs]
        e=mean(share(p,r,'gold') for t,p in ts)
        w=100*sum(ds)/sum(g['total'] for g in gs)
        wl=[mean(share(g['teams'][s][1],r,'gold') for g in gs) for s in [0,1]]
        high=[(t,p) for t,p in ts if t['kill_num'] and kp(t,p,r)>=2/3]
        low=[g for g in gs if g['teams'][0][0]['kill_num'] and kp(*g['teams'][0],r)<.5]
        out1=[(t,p) for t,p in ts if most(p,r,'hurt_to_hero_total')]
        obs.append(dict(组别=tag,分路=r,小局数=len(gs),队局=len(ts),平均经济占比=e,胜方占比=wl[0],负方占比=wl[1],经济差权重=w,局均对位差=mean(ds),中位差=median(ds),胜方对位落后=sum(v<0 for v in ds),胜方对位领先=sum(v>0 for v in ds),胜方对位领先时平均差=avg(v for v in ds if v>0),胜方对位落后时平均差=avg(v for v in ds if v<0),队内经济第一=sum(most(p,r,'gold') for t,p in ts),输出比=mean(share(p,r,'hurt_to_hero_total') for t,p in ts),承伤比=mean(share(p,r,'be_hurt_by_hero_total') for t,p in ts),参团率=100*mean(kp(t,p,r) for t,p in ts if t['kill_num']),参团有效队局=sum(t['kill_num']>0 for t,p in ts),参团至少三分之二=len(high),高参团且承伤第一=sum(most(p,r,'be_hurt_by_hero_total') for t,p in high),胜方参团不足半数=len(low),其中对位领先=sum(g['diff'][j]>0 for g in low),队内英雄输出第一=len(out1),输出第一但经济非第一=sum(not most(p,r,'gold') for t,p in out1),胜方MVP=sum(p[r]['is_mvp'] for t,p in ts if t['is_win']),持有惩击次数=sum(smite(p[r]) for t,p in ts)))
    assert abs(sum(o['经济差权重'] for o in obs)-100)<1e-5
    return obs
def objective(tag,gs):
    ts=[tp for g in gs for tp in g['teams']]
    def diff(g,f):return g['teams'][0][0][f]-g['teams'][1][0][f]
    def both(g):return diff(g,'kill_dark_tyrant_num')>0 and diff(g,'kill_shadow_dragon_num')>0
    out=[]
    for case,sub in [('全部',gs),('胜方打野对位落后',[g for g in gs if g['diff'][1]<0]),('胜方打野落后至少1000金',[g for g in gs if g['diff'][1]<=-1000])]:
        z=[a for g in sub for a in g['teams']]
        out.append(dict(组别=tag,情况=case,局数=len(sub),队局数=len(z),仅打野带惩击=sum([r for r in ROLES if smite(p[r])]==['打野'] for t,p in z),未识别技能人次=sum(not (q.get('SummonerAbilityInfo') or {}).get('summoner_ability_name') for t,p in z for q in p.values()),胜方暗影暴君更多=sum(diff(g,'kill_dark_tyrant_num')>0 for g in sub),胜方暗影主宰更多=sum(diff(g,'kill_shadow_dragon_num')>0 for g in sub),胜方两项均更多=sum(both(g) for g in sub),团队打野参与至少三分之二击杀=sum(kp(*g['teams'][0],'打野')>=2/3 for g in sub if g['teams'][0][0]['kill_num'])))
    return out
def conflicts(tag,gs):
    out=[]
    for i,r in enumerate(ROLES):
        if i==1:continue
        vs=[g for g in gs if g['diff'][i]*g['diff'][1]<0]
        tight=[g for g in vs if abs(g['total'])<=0.05*mean(t['gold'] for t,p in g['teams'])]
        matched=[g for g in vs if min(abs(g['diff'][i]),abs(g['diff'][1]))>=500 and max(abs(g['diff'][i]),abs(g['diff'][1]))<=2*min(abs(g['diff'][i]),abs(g['diff'][1]))]
        for nm,part in [('对位领先分属两队',vs),('总经济差不超过两队均值5%',tight),('两路差距均超或等于500且大者不超过小者两倍',matched)]:
            n=len(part)
            a=sum(g['diff'][1]>0 for g in part)
            out.append(dict(组别=tag,与打野比较=r,筛选=nm,小局数=n,打野经济领先方获胜=a,比例=100*a/n if n else ''))
    return out
def jack(tag,gs):
    arr=[]
    for m in sorted(set(g['match'] for g in gs)):
        sub=[g for g in gs if g['match']!=m]
        w=[100*sum(g['diff'][i] for g in sub)/sum(g['total'] for g in sub) for i in range(5)]
        arr.append(dict(组别=tag,剔除系列赛=m,剩余局数=len(sub),**dict(zip(ROLES,w)),首位=ROLES[w.index(max(w))]))
    return arr
def heroes(tag,gs):
    group=defaultdict(list)
    for g in gs:
        for t,p in g['teams']:group[p['打野']['hero_name']].append((t,p))
    out=[]
    for name,z in sorted(group.items(),key=lambda a:-len(a[1])):
        out.append(dict(组别=tag,英雄=name,队局=len(z),胜局=sum(1 for t,p in z if t['is_win']),**{r+'经济占比':mean(share(p,r,'gold') for t,p in z) for r in ROLES},打野输出比=mean(share(p,'打野','hurt_to_hero_total') for t,p in z),打野承伤比=mean(share(p,'打野','be_hurt_by_hero_total') for t,p in z),打野队内经济第一=sum(most(p,'打野','gold') for t,p in z),发育路队内经济第一=sum(most(p,'发育路','gold') for t,p in z)))
    return out
def duration(tag,gs):
    out=[]
    for nm,a,b in [('短局',0,900),('中局',900,1200),('长局',1200,10**7)]:
        z=[g for g in gs if a<=g['sec']<b]
        if not z:continue
        for i,r in enumerate(ROLES):
            ts=[tp for g in z for tp in g['teams']]
            out.append(dict(组别=tag,时长=nm,分路=r,小局=len(z),队局=len(ts),经济占比=mean(share(p,r,'gold') for t,p in ts),输出比=mean(share(p,r,'hurt_to_hero_total') for t,p in ts),队内输出第一=sum(most(p,r,'hurt_to_hero_total') for t,p in ts),局均对位经济差=mean(g['diff'][i] for g in z),局均团队差=mean(g['total'] for g in z)))
    return out
def bootstrap(tag,gs,seed=20270101,B=5000):
    # Within each event, draw whole best-of series with replacement.
    block=defaultdict(lambda:defaultdict(lambda:[0,0,0]))
    for g in gs:
        row=block[g['year']][g['match']]
        for i,x in enumerate([g['diff'][1],g['diff'][3],g['total']]):row[i]+=x
    pools=[list(v.values()) for v in block.values()]
    gen=Random(seed);diff=[]
    for _ in range(B):
        sample=[row for pool in pools for row in gen.choices(pool,k=len(pool))]
        a,b,c=map(sum,zip(*sample))
        if c>0:diff.append(100*(a-b)/c)
    diff.sort()
    return dict(组别=tag,有效系列赛=sum(len(q) for q in pools),重抽次数=B,正分母次数=len(diff),打野减发育路=100*sum(g['diff'][1]-g['diff'][3] for g in gs)/sum(g['total'] for g in gs),百分位025=diff[int(.025*len(diff))],百分位975=diff[int(.975*len(diff))])
def run():
    sets={};scope=[];fallbacks=[];ex=[];ms=[]
    for id,tag in zip(IDS,labels):
        gs,b,n,f=read(id)
        sets[tag]=gs;ex+=b;fallbacks.extend(f)
        scope.append(dict(赛事=tag,赛事编号=id,原系列赛=n,计入系列赛=len(set(g['match'] for g in gs)),采集=len(gs)+len(b),有效=len(gs),剔除=len(b),只筛唯一打野局数=len(f),只筛打野的经济差权重=100*sum(q[0] for q in f)/sum(q[1] for q in f)))
        for g in gs:
            (t,p),(u,q)=g['teams']
            ms.append(dict(赛事=tag,系列赛=g['match'],序号=g['seq'],小局ID=g['battle'],秒=g['sec'],胜方=t['team_name'],负方=u['team_name'],胜方打野=p['打野']['hero_name'],负方打野=q['打野']['hero_name'],胜方金币=t['gold'],负方金币=u['gold'],**dict(zip(ROLES,g['diff'])),团队差=g['total'],暗影暴君数量差=t['kill_dark_tyrant_num']-u['kill_dark_tyrant_num'],暗影主宰数量差=t['kill_shadow_dragon_num']-u['kill_shadow_dragon_num']))
    assert len(set(m['小局ID'] for m in ms))==len(ms)
    write('coverage',scope);write('excluded',ex);write('games',ms)
    sets['26年三项']=sum([sets[x] for x in labels[1:4]],[])
    sets['前四项']=sets[labels[0]]+sets['26年三项']
    sets['全部']=sets['前四项']+sets[labels[4]]
    for fn,fun in [('roles',rollup),('objectives',objective),('split',conflicts),('leave_one',jack),('jungle_heroes',heroes),('length',duration)]:
        write(fn,[d for tag,gs in sets.items() for d in fun(tag,gs)])
    write('interval',[bootstrap(tag,sets[tag]) for tag in [labels[4],'26年三项','前四项','全部']])
    print('OK',[(k,len(z)) for k,z in sets.items()])
if __name__=='__main__':run()
