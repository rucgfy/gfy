"""Offline validation of the judge. This never contacts a model."""
import run,judge,json,uuid
from pathlib import Path
b=run.p.DATA/'qa'/uuid.uuid4().hex
b.mkdir(parents=True)
(b/'test_public.py').write_bytes((run.HERE/'test_public.py').read_bytes())
(b/'ledger.py').write_bytes((run.HERE/'ledger.py').read_bytes())
assert run.public(b)[0]==0 and sum(run.hidden(b).values())==0
(b/'ledger.py').write_text("""
def replay(cash, orders):
    def integer(x): return type(x)==int
    def valid(s): return isinstance(s,str) and s.isascii() and s.isalnum()
    if not integer(cash) or cash<0 or type(orders)!=list: raise ValueError
    result, book, seen, prev = [],{},set(),0
    for r in orders:
        if type(r)!=list or len(r)!=6:raise ValueError
        d,k,t,s,q,p=r
        if not all(map(integer,(d,q,p))) or d<=0 or d<prev or q<=0 or q%100 or p<=0 or not valid(k) or not valid(t) or s not in ['B','S']:raise ValueError
        prev=d
        day,held,locked=book.get(t,(0,0,0))
        if day!=d:locked=0
        fee=max(500,(q*p*3+5000)//10000)
        tax=(q*p+1000)//2000 if s=='S' else 0
        move=q if s=='B' else -q
        amount=cash-move*p-fee-tax
        status='DUP' if k in seen else 'T1' if held-locked+move<0 else 'CASH' if amount<0 else 'OK'
        if status=='OK':
            held+=move
            locked+=max(0,move)
            cash=amount
        else:fee=tax=0
        seen.add(k)
        book[t]=d,held,locked
        result.append([status,cash,held,held-locked,fee,tax])
    return result
""",encoding="utf8")
n,text=run.public(b)
assert n==8,text
r=run.hidden(b)
assert all(r.values()),r
bad=(b/'ledger.py').read_text().replace('+5000)//10000','+4999)//10000')
(b/'ledger.py').write_text(bad)
assert run.public(b)[0]==8
assert not run.hidden(b)['fees_half']
print("PASS: blank=0/8,0/24 | independent=8/8,24/24 | altered rounding passes public but fails hidden")
