"""No model calls. Validate the frozen tests with hand anchors and an alternative implementation."""
import run,judge as j,uuid
from pathlib import Path
HERE=Path(__file__).resolve().parent
folder=run.p.DATA/'qa'/uuid.uuid4().hex
folder.mkdir(parents=True)
(folder/'test_public.py').write_bytes((HERE/'test_public.py').read_bytes())
for name in run.NAMES:(folder/(name+'.py')).write_text('pass\n')
assert run.public(folder)[0]==0
assert sum(run.hidden(folder).values())==0
t=j.cases()
assert t['cash_round'][0][2]==[1675502,{},[]]
assert t['cash_round'][1][2]==[0,{'X':100},[['X',100,503,0]]]
assert t['trade_priority'][0][2]==[10000,{'B':100},[['B',100,500,0]]]
assert t['pit_revoke'][0][2]==['Y']
assert t['pnl_swap'][0][2]==[-3000,2600,1014]
assert t['mdd_start'][1][2]==[1,1]
src="""
=== factors.py ===
from fractions import Fraction
def pick(bars,facts,t,k):
    if t==0:return []
    valid={}
    for i,(s,q,d,v) in enumerate(facts):
        if d<=t and (s not in valid or valid[s][:2]<=(q,d)):valid[s]=(q,d,v)
    pool=[s for s in valid if valid[s][2] is not None and bars[t][s][2]!='H']
    def ranks(f):
        vals=sorted(map(f,pool),reverse=True)
        first={v:i for i,v in reversed(list(enumerate(vals,1)))}
        return {s:first[f(s)] for s in pool}
    a=ranks(lambda s:valid[s][2])
    b=ranks(lambda s:Fraction(bars[t][s][1],bars[t-1][s][1]))
    return sorted(pool,key=lambda s:(2*a[s]+b[s],s))[:k]
=== broker.py ===
def rebalance(cash,pos,quotes,targets):
    mark=sum(quotes[s][0]*q for s,q in pos.items())+cash
    desired={s:mark//len(targets)//quotes[s][0]//100*100 for s in targets}
    pos=pos.copy();fills=[]
    for side,names in [(-1,sorted(pos)),(1,targets)]:
        for s in names:
            p,_,flag=quotes[s]
            q=desired.get(s,0)-pos.get(s,0)
            if q*side<=0 or flag in ('H','U' if q>0 else 'D'):continue
            if q>0:
                # n + floor((3n+5000)/10000) <= cash
                cap=min(cash-500,(10000*cash+4999)//10003)
                q=min(q,cap//p//100*100)
                if q<=0:continue
            c=max(500,(3*abs(p*q)+5000)//10000)
            tax=(abs(p*q)+1000)//2000 if q<0 else 0
            if p*q+c+tax>cash:continue
            cash-=p*q+c+tax
            pos[s]=pos.get(s,0)+q
            if not pos[s]:pos.pop(s)
            fills.append([s,q,c,tax])
    return [cash,pos,fills]
=== analytics.py ===
import math
def attribute(before,after,prev,quotes,fills):
    return [sum((quotes[s][0]-prev[s][1])*n for s,n in before.items()),
            sum((quotes[s][1]-quotes[s][0])*n for s,n in after.items()),sum(c+t for _,_,c,t in fills)]
def drawdown(initial,navs):
    a,b=0,1
    for v in navs:
        initial=max(initial,v)
        if (initial-v)*b>initial*a:a,b=initial-v,initial
    d=math.gcd(a,b)
    return [a//d,b//d]
=== engine.py ===
import factors,broker,analytics
def run(bars,facts,cash,k,every):
    init=cash;daily=[];pos={};order=None
    for t,quotes in enumerate(bars):
        old=pos
        fills=[]
        if order is not None:cash,pos,fills=broker.rebalance(cash,pos,quotes,order)
        order=factors.pick(bars,facts,t,k) if t>=1 and (t-1)%every==0 else None
        nav=cash+sum(n*quotes[s][1] for s,n in pos.items())
        daily.append([order,fills,cash,pos,nav,analytics.attribute(old,pos,bars[t-1],quotes,fills) if t else [0,0,0]])
    return [daily,analytics.drawdown(init,[r[4] for r in daily])]
"""
files,ask=run.split(src)
assert len(files)==4 and not ask
for name,txt in files.items():(folder/name).write_text(txt,encoding='utf8')
n,logs=run.public(folder)
assert n==8,logs
g=run.hidden(folder)
assert all(g.values()),[k for k,v in g.items() if not v]
for name,x,y in [('factors.py','valid[s][:2]<=(q,d)','valid[s][:2]<(q,d)'),('broker.py','+5000)//10000','+4999)//10000')]:
    (folder/name).write_text(files[name].replace(x,y),encoding='utf8')
assert run.public(folder)[0]==8
bad=run.hidden(folder)
assert not bad['pit_same'] and not bad['cash_round']
print('Checks passed: blank 0/40, independent 40/40, mutant public 8/8, hidden failures:',[k for k,v in bad.items() if not v])
