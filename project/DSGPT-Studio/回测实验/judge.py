"""Small-input oracle. Deliberately uses pairwise comparison, separate from submitted ranking code."""
from fractions import Fraction
from random import Random
from copy import deepcopy
import json

CATEGORIES={'pit':'公告与修订','rank':'排名与并列','price':'价格限制','cash':'整手和费用',
            'trade':'换仓顺序','pnl':'归因','mdd':'回撤','time':'信号时点','edge':'组合边界','mix':'混合路径'}

def pick(bars,facts,t,k):
    if t==0:return []
    values={}
    for x,(_,c,flag) in bars[t].items():
        pairs=[(q,d,i,v) for i,(s,q,d,v) in enumerate(facts) if s==x and d<=t]
        if not pairs or flag=='H':continue
        best=max(pairs)[-1]
        if best is not None:values[x]=(best,Fraction(c,bars[t-1][x][1]))
    def score(x):
        return sum(2*(v[0]>values[x][0])+(v[1]>values[x][1]) for v in values.values()),x
    return sorted(values,key=score)[:k]

def rebalance(cash,pos,quotes,targets):
    book=pos.copy()
    gross=cash+sum(q*quotes[x][0] for x,q in book.items())
    change={x:(gross//(len(targets)*quotes[x][0]*100)*100 if x in targets else 0)-pos.get(x,0) for x in quotes}
    deals=[]
    def calc(q):
        amount=q*op
        fee=max(500,int(Fraction(abs(amount)*3,10000)+Fraction(1,2)))
        tax=int(Fraction(-amount,2000)+Fraction(1,2)) if q<0 else 0
        return cash-amount-fee-tax,fee,tax
    for x in sorted(x for x in change if change[x]<0)+[x for x in targets if change[x]>0]:
        op,_,flag=quotes[x]
        q=change[x]
        if flag=='H' or (flag=='D' and q<0) or (flag=='U' and q>0):continue
        if q>0:
            lo,hi=0,q//100+1
            while hi-lo>1:
                mid=(lo+hi)//2
                if calc(mid*100)[0]>=0:lo=mid
                else:hi=mid
            q=lo*100
        nxt,fee,tax=calc(q)
        if q and nxt>=0:
            cash=nxt
            book[x]=book.get(x,0)+q
            deals.append([x,q,fee,tax])
    return [cash,{x:q for x,q in book.items() if q},deals]

def attribute(before,after,prev,quotes,fills):
    def mark(pos,m,j):return sum(n*m[x][j] for x,n in pos.items())
    return [mark(before,quotes,0)-mark(before,prev,1),mark(after,quotes,1)-mark(after,quotes,0),sum(f[2]+f[3] for f in fills)]

def drawdown(initial,navs):
    p=[initial]+navs
    f=max(Fraction(max(p[:i+1])-n,max(p[:i+1])) for i,n in enumerate(p))
    return [f.numerator,f.denominator]

def run(bars,facts,cash,k,every):
    init=cash
    rows=[]
    pos={}
    schedule={t:pick(bars,facts,t,k) for t in range(1,len(bars),every)}
    nav=cash
    for t,quotes in enumerate(bars):
        old=pos
        trades=[]
        if t-1 in schedule:
            cash,pos,trades=rebalance(cash,pos,quotes,schedule[t-1])
        pnl=attribute(old,pos,bars[t-1],quotes,trades)
        value=cash+sum(n*quotes[x][1] for x,n in pos.items())
        assert value-nav==pnl[0]+pnl[1]-pnl[2]
        nav=value
        rows.append([schedule.get(t),trades,cash,pos,nav,pnl])
    return [rows,drawdown(init,[r[4] for r in rows])]

def Q(**data):
    return {x:[v,v,'N'] if isinstance(v,int) else list(v) for x,v in data.items()}

def market(seed,length=25):
    rng=Random(seed)
    last={'A':97,'B':121,'C':250,'D':45,'E':1030,'F':455}
    bars=[];facts=[]
    for t in range(length):
        row={}
        for x,c in last.items():
            flag=rng.choice('NNNNNUDH') if t else 'N'
            op=c if flag=='H' else max(1,c+rng.randint(-9,9))
            end=op if flag=='H' else max(1,op+rng.randint(-7,7))
            row[x]=[op,end,flag]
            last[x]=end
            if t%3==0 or rng.random()<.13:
                facts.append([x,t//5,t+rng.randrange(3),rng.choice([0,1,1,2,3,None,-4])])
        bars.append(row)
    rng.shuffle(facts)
    return bars,facts

def cases():
    out={}
    def group(name,func,*args):
        out[name]=[(func.__name__,a,func(*a)) for a in args]
    base=[Q(X=100,Y=100),Q(X=120,Y=105)]
    facts=[['X',1,0,3],['Y',1,0,2]]
    for name,extra in [('future',[['X',3,2,0]]),('stale',[['Y',0,1,7]]),
                       ('revoke',[['X',1,1,None]]),('same',[['Y',1,1,0],['Y',1,1,9]])]:
        group('pit_'+name,pick,[base,facts+extra,1,2],[base,list(reversed(facts+extra)),1,1])
    def ranked(vals,old,cur,k=10):
        names="ZYXWV"[:len(vals)]
        return [[Q(**dict(zip(names,old))),Q(**dict(zip(names,cur)))],
                [[x,1,0,v] for x,v in zip(names,vals)],1,k]
    group('rank_skip',pick,ranked([3,3,1,2,1],[100]*5,[101,102,105,104,103]),ranked([0,1,1,1,2],[7]*5,[11,9,9,9,5]))
    group('rank_exact',pick,ranked([1,1],[10**25]*2,[10**25+1,10**25]),ranked([1,1,1],[3,6,9],[1,2,3]))
    group('rank_halt',pick,ranked([1,9,1],[[2,2,'H'],5,4],[[4,4,'U'],[5,5,'H'],[3,3,'D']]))
    group('rank_tie',pick,ranked([0,1,0],[1,1,1],[4,2,3],2),[base,facts,0,1])
    for flag in 'UDHN':
        group('price_'+flag,rebalance,[20500,{},Q(X=(100,100,flag)),['X']],[1000,{'X':200},Q(X=(100,100,flag)),[]])
    group('cash_min',rebalance,*[[c,{},Q(X=100),['X']] for c in [1,10499,10500,20000,20500]])
    group('cash_round',rebalance,*[[c,{},Q(X=16750),['X']] for c in [1675502,1675503]], [0,{'X':100},Q(X=16750),[]])
    group('cash_loss',rebalance,[0,{'X':100},Q(X=1),[]],[400,{'X':100},Q(X=1),[]])
    group('cash_huge',rebalance,[10**23,{},Q(X=101),['X']],[10**13,{'X':10**14},Q(X=(50,49,'D'),Y=50),['Y']])
    group('trade_lock',rebalance,[10200,{'A':200},Q(A=(100,100,'D'),B=100,C=100),['C','B']])
    group('trade_sell',rebalance,[1000,{'Z':200,'D':100},Q(A=50,D=110,Z=60),['A']])
    group('trade_retain',rebalance,[1200,{'A':500,'B':100},Q(A=100,B=200),['B','A']])
    group('trade_priority',rebalance,[20500,{},Q(A=100,B=100),['B','A']],[20500,{},Q(A=100,B=(100,100,'U')),['B','A']])
    group('pnl_buy',attribute,[{}, {'Y':100},Q(Y=7),Q(Y=(13,8,'N')),[['Y',100,500,0]]])
    group('pnl_swap',attribute,[{'A':300},{'B':200},Q(A=100,B=70),Q(A=(90,99,'U'),B=(80,93,'D')),[['A',-300,500,14],['B',200,500,0]]])
    group('pnl_hold',attribute,[{'X':300},{'X':300},Q(X=10),Q(X=(12,11,'N')),[]])
    group('pnl_trim',attribute,[{'X':500},{'X':100},Q(X=12),Q(X=(10,15,'N')),[['X',-400,500,2]]])
    group('mdd_start',drawdown,[200,[150,151,180]],[4,[0,2]])
    group('mdd_late',drawdown,[80,[120,90,110,60,200]],[10,[20,12,80,45]])
    group('mdd_integer',drawdown,[10**30,[10**30-1,10**30+2,10**30-2]])
    group('mdd_flat',drawdown,[99,[]],[10,[10,11,11]])
    group('time_short',run,[base[:1],facts,30000,1,1],[base,facts,30000,1,1])
    group('time_lag',run,[base+[Q(X=(90,101,'N'),Y=5),Q(X=70,Y=300)],facts+[['Y',2,2,99]],60000,1,1])
    group('time_stride',run,[base+[Q(X=90,Y=100)]*6,facts+[['X',2,2,None]],51000,1,3])
    paths,news=market(310)
    group('time_prefix',run,*[[paths[:n],news,205300,2,2] for n in (3,7,16,25)])
    group('edge_empty',run,[base+[Q(X=100,Y=100)]*3,facts+[['X',2,2,None],['Y',2,2,None]],40000,2,1])
    group('edge_stuck',run,[base+[Q(X=100,Y=100),Q(X=(100,100,'H'),Y=10),Q(X=150,Y=105)],facts+[['Y',2,2,8]],41000,1,2])
    group('edge_retry',run,[base+[Q(X=(99,99,'U'),Y=40),Q(X=100,Y=50),Q(X=120,Y=50)],facts,50500,1,3])
    group('edge_marks',run,[base+[Q(X=(95,109,'N'),Y=90),Q(X=(115,85,'N'),Y=90),Q(X=70,Y=90)],facts,80000,1,4])
    for seed in (11,27,62,98):
        b,f=market(seed,38)
        group('mix_'+str(seed),run,*[[b,f,c,k,e] for c,k,e in ((99500,2,1),(1000000,3,3),(50200,1,4))])
    assert len(out)==40
    return out

DRIVER="""
import sys, json, copy, importlib
sys.path.insert(0,'.')
modules=dict(pick='factors',rebalance='broker',attribute='analytics',drawdown='analytics',run='engine')
def single(name,args):
    before=copy.deepcopy(args)
    try:
        result=getattr(importlib.import_module(modules[name]),name)(*args)
        if args!=before:return 'mutated'
        def check(x):
            if type(x)==list:return all(map(check,x))
            if type(x)==dict:return all(map(check,x.values()))
            return type(x) in (int,str) or x is None
        return result if check(result) else 'bad type'
    except Exception as exc:return 'error '+type(exc).__name__
print(json.dumps([single(*r) for r in json.load(sys.stdin)]))
"""
def score(invoke):
    tests=cases()
    huge=tests.pop("cash_huge")
    flat=[[n,a] for group in tests.values() for n,a,_ in group]
    outputs=invoke(DRIVER,json.dumps(flat))
    if len(outputs)!=len(flat):raise RuntimeError("判分输出不完整")
    it=iter(outputs)
    grades={}
    for key,group in tests.items():
        matches=[next(it)==expected for _,_,expected in group]
        grades[key]=all(matches)
    try:
        actual=invoke(DRIVER,json.dumps([[n,a] for n,a,_ in huge]),stress=True)
        grades["cash_huge"]=actual==[v for _,_,v in huge]
    except TimeoutError:
        grades["cash_huge"]=False
    return grades
