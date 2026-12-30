"""Host-side hidden cases. Candidate receives only each function's input at grading."""
from decimal import Decimal, ROUND_HALF_UP, localcontext
from random import Random
import json


def order(d=1,oid="a",t="X",side="B",qty=100,price=100):
    return [d,oid,t,side,qty,price]


def oracle(cash,orders):
    # Independent, deliberately simple reference. For small test data, sweep at day boundaries.
    seen=set()
    holdings={}
    available={}
    day=0
    out=[]
    def fee(n,r):
        with localcontext() as c:
            c.prec=100
            return int((Decimal(n)*Decimal(r)).to_integral_value(rounding=ROUND_HALF_UP))
    for d,oid,t,s,q,p in orders:
        if d!=day:
            available=holdings.copy()
            day=d
        h=holdings.get(t,0)
        a=available.get(t,0)
        n=q*p
        commission=max(500,fee(n,'0.0003'))
        tax=fee(n,'0.0005') if s=='S' else 0
        after=cash+(n if s=='S' else -n)-commission-tax
        if oid in seen: status="DUP"
        elif s=='S' and q>a: status="T1"
        elif after<0: status="CASH"
        else: status="OK"
        seen.add(oid)
        if status=="OK":
            cash=after
            h+=q if s=="B" else -q
            if s=="S": a-=q
            holdings[t]=h
            available[t]=a
        else: commission=tax=0
        out.append([status,cash,h,a,commission,tax])
    return out


def cases():
    rows=[]
    def add(key,cash,orders):
        rows.append((key,[[cash,orders,oracle(cash,orders)]]))
    def reject(key,*inputs):
        rows.append((key,[[c,o,None] for c,o in inputs]))
    def bad(key,*orders): reject(key,*[(100000,[o]) for o in orders])
    o=order
    add('fees_min',1670500,[o(price=16666),o(2,'s','X','S',100,16666)])
    add('fees_half',10**8,[o(price=16750),o(2,'s','X','S',100,16750)])
    add('fees_tax',100000,[o(qty=300),o(2,'b','X','S',100,10),o(2,'c','X','S',100,30),o(2,'d','X','S',100,9)])
    add('fees_large',10**52,[o(price=10**44+16750),o(2,'s','X','S',100,10**45+10)])
    add('cash_exact',1675503,[o(price=16750)])
    add('cash_short',1675502,[o(price=16750)])
    add('cash_sell_loss',10500,[o(),o(2,'s','X','S',100,1),o(2,'u','X','S',100,5)])
    add('cash_shared',20000,[o(),o(1,'b','Y'),o(2,'s','X','S'),o(2,'c','Y')])
    add('day_intraday',100000,[o(qty=200),o(2,'b'),o(2,'s','X','S',200),o(2,'u','X','S'),o(3,'v','X','S')])
    add('day_reject',10500,[o(),o(2,'z'),o(2,'y','X','S')])
    add('day_lazy',200000,[o(),o(1,'b','Y'),o(5,'s','Y','S'),o(30,'z','X','S')])
    add('day_partial',200000,[o(qty=300),o(3,'b','X','S',100),o(3,'c','X','S',300),o(3,'d','X','S',200)])
    add('dup_failure',11000,[o(price=1000),o(1,'a','Y','S'),o(1,'a','X','B',100,10)])
    add('dup_unlock',20000,[o(),o(2,'a'),o(2,'a','Z','S'),o(2,'b','X','S')])
    add('dup_case',90000,[o(),o(1,'A','x'),o(2,'a','x'),o(2,'A','X')])
    add('dup_t1',100000,[o(side='S'),o(1,'new'),o(2,'a','X','S')])
    reject('invalid_cash',(-1,[]),(True,[]),(1.0,[]),(1,{}),(1,None))
    bad('invalid_numbers',o(d=True),o(d=0),o(qty=100.0),o(price=True),o(price=-1),o(qty=0),o(qty=-100))
    bad('invalid_id',o(oid=''),o(t='A_1'),o(oid='张'),o(t=' '),o(oid=1),o(side='b'),o(t='a\n'))
    reject('invalid_shape',(0,[o(),o(qty=50)]),(0,[None]),(0,[o()[:-1]]),(0,[o(),o(d=3),o(d=2)]))
    for seed in (7,19,83,123):
        rng=Random(seed)
        batch=[]
        for i in range(240):
            batch.append(o(1+i//9,str(rng.randrange(480)),rng.choice(['01','A','a','X']),
                           rng.choice('BS'),rng.choice([100,200,500]),rng.choice([1,10,105,1000,16750,16667])))
        add('mixed_'+str(seed),8000000,batch)
    assert len(rows)==24 and len({r[0] for r in rows})==24
    return rows


# Only this adapter and raw inputs enter the grading process. Expected answers stay in the parent.
DRIVER = """
import json, sys, copy
sys.path.insert(0, '.')
from ledger import replay
def call(c,rows):
    old=copy.deepcopy(rows)
    try: out=replay(c, rows)
    except ValueError: return 'invalid' if rows==old else 'changed'
    except BaseException: return 'error'
    if old!=rows or type(out)!=list: return 'bad'
    for line in out:
        if type(line)!=list or len(line)!=6 or type(line[0])!=str or not all(type(x)==int for x in line[1:]):return 'bad'
    return out
print(json.dumps([[call(c,r) for c,r in group] for group in json.load(sys.stdin)]))
"""


def grade(run):
    test=cases()
    inputs=[[[c,orders] for c,orders,_ in group] for _,group in test]
    result=run(DRIVER,json.dumps(inputs))
    if not isinstance(result,list) or len(result)!=len(test): raise ValueError('判分输出缺失')
    return {name:actual==[v if v is not None else 'invalid' for _,_,v in group]
            for (name,group),actual in zip(test,result)}
