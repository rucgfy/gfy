import unittest
import factors, broker, analytics, engine

def quotes(x, flag='N'):
    return {'X':[x,x,flag]}

class Public(unittest.TestCase):
    def test_future(self):
        self.assertEqual(factors.pick([quotes(5),quotes(6)],[['X',1,2,7]],1,1), [])

    def test_momentum(self):
        bars=[{'X':[5,5,'N'],'Y':[10,10,'N']},{'X':[5,5,'N'],'Y':[10,11,'N']}]
        self.assertEqual(factors.pick(bars,[['X',1,0,1],['Y',1,0,1]],1,1), ['Y'])

    def test_fee(self):
        self.assertEqual(broker.rebalance(100000,{},quotes(1000),['X']),[100000,{},[]])
        self.assertEqual(broker.rebalance(100500,{},quotes(1000),['X']),[0,{'X':100},[['X',100,500,0]]])

    def test_lock(self):
        self.assertEqual(broker.rebalance(0,{'X':100},quotes(100,'D'),[]),[0,{'X':100},[]])

    def test_attribution(self):
        self.assertEqual(analytics.attribute({'X':100},{'X':200},quotes(100),{'X':[120,110,'N']},[['X',100,500,0]]),[2000,-2000,500])

    def test_drawdown(self):
        self.assertEqual(analytics.drawdown(100,[120,90,150]),[1,4])

    def test_execution(self):
        self.assertEqual(engine.run([quotes(100),quotes(100),{'X':[100,102,'N']}],[['X',1,0,1]],11000,1,1),[
          [[None,[],11000,{},11000,[0,0,0]],[['X'],[],11000,{},11000,[0,0,0]],
           [['X'],[['X',100,500,0]],500,{'X':100},10700,[0,200,500]]],[3,110]])

    def test_schedule(self):
        r=engine.run([quotes(100)]*5,[],10000,1,2)
        self.assertEqual([row[0] for row in r[0]],[None,[],None,[],None])
