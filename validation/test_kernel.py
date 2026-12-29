"""Synthetic furniture parts exercise the neutral kernel without beverage labels or data."""
import sys,itertools,unittest,math,random
from pathlib import Path
from copy import deepcopy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core.contract import ContractError,Item,Axis,run_grid,convert,experiments
from core.model import Recipe,Library,evaluate,replay,dependencies
from core.propagate import interventions,edit_run
from core.challenge import box,difference,challenge
from core.portfolio import block,replay_block
from core.polytope import Region,ablate,check_deletions


def sample(keys=('front','back'),reverse=False,high=1.5):
    lib=Library('test-index')
    lib.source('lab',locator='fixture A',basis='algebra',limitations='invented',permission='local')
    for f,u,vs in [('parts','kg',[1.,3.,5.]),('machining','kWh',[.5,1.,2.])]:
        lib.factor(f,u,vs,f,['lab'],'test','screening')
    for k,u,v in [('stock','g',[900,1000,1100]),('loss','fraction',[.1,.15,.2]),('drive','kWh/kg',[.5,1.,high])]:
        lib.parameter(k,u,v,k,['lab'],'test','fixture')
    def build(item,point):
        g=Recipe(lib,item,point)
        unit=g.p('stock','kg');loss=g.p('loss','fraction')
        g.guard('loss',loss,0,.6)
        drive=g.p('drive','kWh/kg',0 if point['speed']=='low'else 2)
        n=1 if item.group=='small'else 2
        wood=n*unit/(1.-loss)
        power=drive*wood
        g.flow('cut',wood,'kg','parts','purchase','material')
        g.flow('power',power*3.6,'MJ','machining','plant','processing')
        g.meter('output',1.,'piece');g.meter('stock',wood,'kg');g.meter('power',power,'kWh')
        g.balance('saw',wood,n*unit+wood*loss,'kg')
        return g.finish()
    items={};bundles={}
    for i,k in enumerate(keys):
        item=items[k]=Item(k,k,'piece',1.,'piece','small' if i%2==0 else 'large','board',{'layer':'substrate'},('lab',))
        axis=Axis('speed',('low','high') if not reverse else ('high','low'),'low','testing')
        bundles[k],_=run_grid(item,[axis],build)
    return items,bundles,lib


def portfolio(power):
    items,bundles,lib=sample()
    shape=dict(driver='output',scale=10.,low=10.,high=10.,unit='piece')
    b=[dict(key=k,unit=u,parts=[dict(meter=k)],low=v,high=v,normal=v,elastic=v)
        for k,u,v in [('power','kWh',power),('stock','kg',15/.85)]]
    return block(items,bundles,lib,shape,b,[['product'],['group'],['product','switch.speed'],['switch.speed']],providers=True)


class TestNeutral(unittest.TestCase):
    def test_units(self):
        self.assertEqual(convert(500.,'g','kg'),.5)
        self.assertEqual(convert(1.,'GJ','MJ'),1000.)
        self.assertEqual(convert(3.,'kWh','MJ'),10.8)
        for a,b in [('kg','L'),('kg','piece'),('kWh','kg')]:
            with self.assertRaises(ContractError):convert(1.,a,b)
    def test_bad_inputs(self):
        items,_,lib=sample()
        with self.assertRaises(ContractError):lib.parameter('loss','g',[5,2,7],'q',['lab'],'a','b')
        with self.assertRaises(ContractError):lib.source('fake',basis='x',locator='y',limitations='z',permission='review')
        with self.assertRaises(ContractError):lib.factor('parts','kg',[2,3,5],'p',['lab'],'a','b')
        with self.assertRaises(ContractError):lib.parameter('extra','g',[0,float('inf'),float('inf')],'p',['lab'],'a','b')
        with self.assertRaises(ContractError):list(experiments([Axis('unit',('us','us'),'us','dup')]))
    def test_grid(self):
        items,b,lib=sample();a=items['front']
        with self.assertRaises(ContractError):run_grid(a,[],lambda i,v:{},exclude=lambda i,v:'missing')
        self.assertEqual(len(list(experiments([]))),1)
        self.assertEqual(len(list(experiments([Axis('p',('a','b'),'b','count'),Axis('q',('h','i','j'),'i','count')]))),6)
    def test_recipe(self):
        items,b,lib=sample()
        c=b['front'][0];self.assertAlmostEqual(c['impact'],3.5/.85)
        self.assertAlmostEqual(c['terms'][1]['quantity'],.5/.85)
        self.assertAlmostEqual(c['meters']['power'],.5/.85)
        self.assertAlmostEqual(b['back'][1]['impact'],9./.85)
        p=lib.programs[c['program']]
        with self.assertRaises(ContractError):replay(p,lib.parameters,{'loss':.75})
        with self.assertRaises(ContractError):
            t=deepcopy(p);t['nodes'][1]=['+',0,3];replay(t,lib.parameters)
        x=Recipe(lib,items['front'],{});a=x.p('stock','kg')
        with self.assertRaises(TypeError):bool(a)
        with self.assertRaises(ContractError):a+Recipe(lib,items['back'],{}).p('stock','kg')
        x.flow('e',a,'kg','parts','plant','bulk');x.balance('mass',a,a+1,'kg')
        with self.assertRaises(ContractError):x.finish()
    def test_propagation(self):
        items,b,lib=sample()
        cases=sum(b.values(),[])
        t=interventions(lib,cases)
        self.assertEqual(t['calls'],40)
        v=t['experiments']['parameter/stock'];self.assertEqual(len(v['members']),2)
        j=edit_run(lib,cases,{'drive':dict(values=[.55,1.,1.5],unit='kWh/kg',source='lab')})
        self.assertEqual(len(j['affected']),2);self.assertEqual(len(j['controls']),2)
        for x in cases:
            if x['case']in j['controls']:self.assertEqual(x['point']['speed'],'high')
            else:self.assertAlmostEqual(j['edits'][x['case']]['delta'],.05*x['coefficients']['parts'])
        with self.assertRaises(ContractError):edit_run(lib,cases,{'stock':dict(values=[1,2,3],unit='kg',source='lab')})
    def test_counterexamples(self):
        a,b,l=sample()
        analysis=challenge(a,b,l)
        pair=next(iter(analysis['pairs'].values()))
        self.assertEqual(pair['cartesian_points'],4)
        self.assertEqual(pair['same_points'],2)
        self.assertIsNotNone(pair['same_switches']['strict'])
        self.assertAlmostEqual(pair['independent']['min']['value'],0.)
        self.assertFalse(pair['independent']['reversible'])
        c,d,m=sample(high=1.6)
        self.assertTrue(next(iter(challenge(c,d,m)['pairs'].values()))['independent']['reversible'])
        self.assertFalse(analysis['products']['back']['stable'])
        self.assertEqual(analysis['products']['front']['minimax'],'material')
    def test_analytic_box(self):
        gen=random.Random(742)
        for _ in range(11):
            q={k:gen.uniform(-1,1)for k in 'abcdef'}
            f={k:{'values':[gen.random(),1.,1.+gen.random()]}for k in q}
            a=[sum(q[k]*f[k]['values'][s]for k,s in zip(q,corner))for corner in itertools.product([0,2],repeat=len(q))]
            self.assertAlmostEqual(box(q,f),min(a));self.assertAlmostEqual(box(q,f,-1),max(a))
    def test_renaming_and_order(self):
        a,b,l=sample();x,y,z=sample(('other','something','third'),True)
        self.assertEqual({c['vector']for c in b['front']},{c['vector']for c in y['other']})
        self.assertEqual({c['inventory']for c in b['back']},{c['inventory']for c in y['something']})
        self.assertEqual(len(challenge(x,y,z)['pairs']),3)
    def test_feasible(self):
        p=portfolio(15.)
        self.assertTrue(p['compatible']);self.assertLess(replay_block(p)['worst'],1.e-8)
        for entry in p['exposure'].values():
            self.assertAlmostEqual(entry['minimum'],5.)
            self.assertAlmostEqual(entry['maximum'],5.)
        self.assertEqual(p['singleton']['checked'],4)
        self.assertTrue(p['affected']['front'])
    def test_conflict(self):
        p=portfolio(45.)
        self.assertFalse(p['compatible'])
        self.assertTrue(all(not v['needed']for v in p['exact']['scores'].values()))
        self.assertGreater(p['radius'],0.)
        self.assertLess(replay_block(p)['worst'],1.e-7)
    def test_tampering(self):
        p=portfolio(15.)
        p['exact']['original']['solution']={}
        with self.assertRaises(ContractError):replay_block(p)
        p=portfolio(45.);p['exact']['original']['dual']={}
        with self.assertRaises(ContractError):replay_block(p)
        p=portfolio(15.);p['groups'].pop(next(iter(p['groups'])))
        with self.assertRaises(ContractError):replay_block(p)
    def test_group_deletion(self):
        r=Region(['x','y','z'])
        r.interval('count',[1,1,1],1.,1.)
        r.interval('stock',[1,3,3],2.,2.,normal=2.,elastic=2.)
        g={'group':['y','z'],'one':['z'],'other':['y'],'alias':['z','y']}
        v=ablate(r,g)
        self.assertEqual(v['solved'],3)
        self.assertAlmostEqual(v['scores']['group']['min_fraction'],.5)
        self.assertAlmostEqual(v['scores']['group']['incremental_error'],.5)
        self.assertFalse(v['scores']['one']['needed']);self.assertFalse(v['scores']['other']['needed'])
        self.assertLess(check_deletions(r,g,v)['worst'],1.e-8)
if __name__=='__main__':unittest.main()

