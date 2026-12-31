"""Numerical and physical counterexamples; no use of any real organization's input."""
import unittest,os,sys,json,itertools,tempfile,math
from copy import deepcopy
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from test_industries import model,base,line,point
from test_io import dataset
from core.transfer import compatibility
from core.contract import ContractError,digest
from core.propagation_lp import propagate
from core.propagate import interventions
from runtime import structured,execute,ledger,store,tidas
from industries import transfer,food


class IndustryExtensions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        labels=['有机淡味黄油 200 g','搅打稀奶油','谷物饮料燕麦乳 300 mL','杏仁水冰 85g','乳味冰棒 75克','菊花茶植物饮料','奶油奶酪','无糖气泡饮料 350ml','高钙谷物浓浆','椰汁植物蛋白饮料']
        cls.products=[line(i,t,group='奶酪' if i<2 else 'other')for i,t in enumerate(labels)]
        cls.a,cls.s,cls.g,cls.b,cls.c,cls.l=model(cls.products)
    def test_observable_features(self):
        self.assertFalse(self.g)
        self.assertEqual([self.s[str(i)]['route'] for i in range(10)],
         ['butter','cream','grain','waterice','frozen','herbal','cheese','carbonated','grain','plant'])
        self.assertNotEqual(self.a['2'].comparable,self.a['8'].comparable)
        for id in self.a:self.assertEqual(self.c[id]['planned'],len(self.b[id]))
    def test_compound_coproduct(self):
        for c in self.b['0']:
            z=c['meters']
            self.assertAlmostEqual(z['buttermilk']+z['separator_secondary'],z['joint_output'])
            self.assertAlmostEqual(z['raw_milk'],z['batch']+z['joint_output'])
            if c['point']['path']=='wet':self.assertAlmostEqual(z['allocation'],z['batch']/z['raw_milk'])
        for r in ('lean','central','intense'):
            rows=[p for p in self.b['0']if p['point']['package']=='central' and p['point']['recipe']==r]
            self.assertEqual(len(rows),4)
            for key in ('fuel','plant_electricity','useful_heat','raw_milk','joint_output','product'):
                for p in rows:self.assertAlmostEqual(p['meters'][key],rows[0]['meters'][key])
            self.assertGreater(max(p['impact']for p in rows),min(p['impact']for p in rows))
    def test_wet_balance(self):
        for c in self.b['2']:
            m=c['meters'];q={p['key']:p['quantity']for p in c['terms']}
            self.assertAlmostEqual(m['grain_cake']+m['grain_retain'],q['grain_cereal']+m['grain_water'])
            self.assertAlmostEqual(m['food_inputs']+m['batch_water'],m['batch']+m['grain_cake'])
            self.assertAlmostEqual(m['grain_cake'],m['organic_residue'])
            self.assertGreater(m['grain_wet'],q['grain_cereal'])
            self.assertNotIn('milk',c['coefficients'])
    def test_frozen_base(self):
        for c in self.b['3']:
            m=c['meters']
            self.assertNotIn('milk',c['coefficients'])
            self.assertGreater(m['frozen_mass'],0.)
            self.assertLess(m['frozen_mass'],m['batch_water'])
            self.assertAlmostEqual(m['organic_residue'],m['batch']-m['product'])
            self.assertAlmostEqual(m['food_inputs']+m['batch_water'],m['batch'])
        self.assertIn('milk',base(self.b,'4')['coefficients'])
    def test_nutrition_and_format(self):
        a,s,g,b,c,l=model([line('s','豆奶 200mL',packaging='盒'),line('r','燕麦拿铁 350 ml'),line('c','0 蔗糖酸奶'),
                          line('l','0乳糖乳酸菌饮料',packaging='瓶装'),line('t','燕麦乳 0添加糖'),line('w','运动饮料')])
        self.assertFalse(g)
        self.assertEqual(s['r']['route'],'grainlatte')
        self.assertEqual(s['s']['pack'],'laminate')
        self.assertNotIn('coconut',base(b,'s')['coefficients'])
        self.assertIn('oat_dm',base(b,'r')['coefficients'])
        self.assertNotIn('milk',base(b,'r')['coefficients'])
        self.assertIn('milk',point(b,'r',path='mixed')['coefficients'])
        self.assertTrue(s['c']['no_sucrose'])
        self.assertFalse(s['l']['zero']);self.assertIn('sugar',base(b,'l')['coefficients'])
        for k in ['c','t']:
            for r in b[k]:self.assertNotIn('sugar',r['coefficients'])
        left=base(b,'w');right=point(b,'w',path='purchased',recipe='central',package='central')
        self.assertAlmostEqual(left['impact'],right['impact'])
        moves=sum(v['quantity']for v in left['terms'] if v['key']in ('blow','molding'))
        self.assertAlmostEqual(left['meters']['plant_electricity']-right['meters']['plant_electricity'],moves)
    def test_powder_fat_and_moisture(self):
        a,s,g,b,c,l=model([line('x','脱脂奶粉 300 g'),line('z','低脂奶粉 300 g'),line('a','全脂奶粉 300 g')])
        self.assertNotEqual(a['x'].comparable,a['a'].comparable)
        self.assertNotEqual(a['x'].comparable,a['z'].comparable)
        for k in ['x','z']:
            self.assertEqual(len(b[k]),36)
            for rec in b[k]:
                v=rec['meters']
                self.assertGreater(v['powder_cream'],0.)
                self.assertAlmostEqual(v['raw_milk'],sum(v[i] for i in ('batch','concentration','spray','powder_cream')))
                self.assertAlmostEqual(v['powder_feed']*v['powder_solids_in'],v['batch']*[.95,.96,.98][['lean','central','intense'].index(rec['point']['recipe'])])
                if k=='x':
                    self.assertGreaterEqual(v['powder_nonfat_protein'],.34)
                    self.assertLessEqual(v['powder_final_fat'],.015)
        self.assertLess(base(b,'x')['meters']['powder_final_fat'],base(b,'z')['meters']['powder_final_fat'])
        self.assertGreater(base(b,'a')['meters']['powder_final_fat'],.26)

    def test_category_does_not_assert_a_variant(self):
        a,s,g,b,c,l=model([line('a','原味冰淇淋',subcategory='冰淇淋与棒冰'),line('b','清凉棒冰',subcategory='冰淇淋与棒冰'),
             line('c','果味酸奶',family='原味、零糖与含糖三类')])
        self.assertEqual(s['a']['route'],'frozen')
        self.assertEqual(s['b']['route'],'waterice')
        self.assertFalse(s['c']['zero'])

    def test_analogues(self):
        default=store.load(ROOT/'datasets/controls.json')
        case=transfer.compare(self.l,self.b,default)
        self.assertEqual(transfer.compare(self.l,self.b,default,case),case)
        self.assertGreater(len(case['coverage']['examined']),2)
        self.assertTrue(case['coverage']['unmatched'])
        q=case['controls']['cereals']['proof']
        self.assertEqual(q['size'],len(self.b['2'])+len(self.b['8']))
        self.assertEqual(sum(len(x) for x in q['membership'].values()),q['size'])
        bad=deepcopy(default);bad['panels']['cereals']['observations'][0]['unit']='kWh'
        with self.assertRaises(ContractError):transfer.compare(self.l,self.b,bad)

class Unmixing(unittest.TestCase):
    def test_joint_not_individual(self):
        target={k:dict(amount=.7,scale=.7)for k in ['a','b','c','d']}
        pop={str(i):dict(a=x,b=1.-x,c=y,d=1.-y)for i,(x,y)in enumerate(itertools.product([0.,1.],repeat=2))}
        t=compatibility(pop,target)
        self.assertTrue(all(v['inside'] for v in t['marginal'].values()))
        self.assertFalse(t['joint'])
        self.assertAlmostEqual(t['radius'],2/7)
        self.assertEqual(t['minimum_sets'],[['a','b'],['c','d']])
        self.assertEqual(2**4-1,len(t['feasibility'])+t['monotone_implications'])
        for k,z in t['cuts'].items():self.assertAlmostEqual(z['gain'],0.)
        self.assertEqual(compatibility(pop,target,expected=t),t)
        pop['copy']=pop['1']
        self.assertEqual(compatibility(pop,target)['distinct'],4)
        t['joint']=True
        with self.assertRaises(ContractError):compatibility({k:v for k,v in pop.items()if k!='copy'},target,expected=t)
    def test_possible(self):
        t=compatibility({'p':{'x':3.,'y':.2},'q':{'x':5.,'y':0.}},{'x':dict(amount=4.,scale=4.),'y':dict(amount=.1,scale=.1)})
        self.assertTrue(t['joint'])
        self.assertFalse(t['minimum_sets'])
        self.assertEqual(t['monotone_implications'],2)
        with self.assertRaises(ContractError):compatibility({'p':{}},{'x':dict(amount=3.,scale=1.)})

class JointEvidence(unittest.TestCase):
    def case(self,rows):
        w=dict(context=dict(shared_facts=[dict({'scope':'factory','source_evidence_ids':['s1'],
           'valid_period':'2015','locator':'table'},**r)for r in rows]),references={'s1':{}},intake={'year':'2015'})
        return structured.measured(w)
    def test_mixed_period(self):
        r=self.case([dict(qualified_output_t=800.),dict(unit='MWh',grid_electricity=6.,solar_generation=.8),
             dict(withdrawal=16.,unit='t',scope='west'),dict(qualified_output_t=100.,valid_period='2024')])
        self.assertEqual(len(r['scopes']),2);self.assertEqual(len(r['omitted']),1)
        d,b=structured.branches(dict(linked=r))[0]
        self.assertEqual(len(b['measurements']),1)
        self.assertEqual(b['windows'][0]['bounds'],[800.,800.])
        self.assertEqual(b['measurements'][0]['high'],6.8)
    def test_conflict(self):
        r=self.case([dict(unit='t',withdrawal=300,water_intensity=dict(value=2.8,unit='t/t产品')),
            dict(unit='tCO2e',scope_1_plus_2=4.15,combined_intensity=dict(value=63.7,unit='kgCO2e/t产品'))])
        root=next(iter(r['scopes'].values()));self.assertEqual(root['status'],'conflict')
        self.assertGreater(root['gap_t'],30.)
        self.assertEqual(root['windows'][0]['resolution'][0],1.)
        self.assertEqual(len(structured.branches(dict(linked=r))),2)
    def test_independent_response(self):
        d=dataset(rows=['X,饮用天然水,包装水,src,当年产品有据','Y,含乳饮料,食品,src,当年产品有据'])
        w,l,ann,b,a,p,g=execute.prepare(d,'auto');B,C=food.run(l,a,p)
        f=sum(B.values(),[]);idx=interventions(l,f)
        b['windows']=[dict(bounds=[2000.,2000.])]
        b['measurements']=[dict(meter='water',unit='t',amount=3500.,source=['src'])]
        r=ledger.analyze(a,B,l,b);t=propagate(l,f,idx,r)
        self.assertTrue(t['scopes'])
        for name,v in t['scopes'].items():
            self.assertEqual(sum(v['coverage'].values()),len(idx['experiments'])*2)
            self.assertGreater(v['coverage']['solved'],1)
            for k,m in idx['experiments'].items():
                if m['role']=='factor':self.assertEqual(v['endpoints'][k]['low']['status'],'no_path')
        self.assertEqual(propagate(l,f,idx,r,expected=t),t)
        t['buffer']=1.
        with self.assertRaises(ContractError):propagate(l,f,idx,r,expected=t)
    @unittest.skipUnless(os.getenv('CHECK_NATIVE'),'native adapter')
    def test_native_replay(self):
        a,p,g,B,C,l=model([line('t','燕麦乳 250 ml'),line('s','无盐黄油 500g')])
        f=[base(B,key) for key in B]
        temp=ROOT/'validation'/'.scratch';temp.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=temp)as name:
            d=Path(name)
            store.save(d/'session.json',dict(test=True))
            j=store.Journal(d)
            result,ops=execute.native(d,f,j,chunk=1)
            self.assertEqual(len(ops),2)
            self.assertEqual(j.rows[0]['evidence']['action'],'solve')
            ck=store.load(d/'checkpoint.json')
            q=execute.check_operations(ops,f,ck,dict(runtime=store.runtime_id()))
            self.assertEqual(q['requests'],len(f))
            self.assertEqual(execute.native(d,f,j,chunk=1)[1],ops)
            bad=deepcopy(ops);bad['0']['request_sha256'][f[0]['case']]='unrelated'
            with self.assertRaises(ContractError):execute.check_operations(bad,f,ck,dict(runtime=store.runtime_id()))

class Boundaries(unittest.TestCase):
    def test_slack_and_aliases(self):
        from core.boundary import frontier
        from core.polytope import Region,ablate
        from core.portfolio import corridor
        r=Region(['i','j','k'])
        r.interval('production',[1.,1.,1.],1.,1.)
        r.interval('Y',[1.,3.,3.],2.,2.,normal=2.,elastic=2.)
        r.interval('X',[1.,1.,1.],1.,1.,normal=1.,elastic=1.)
        groups={'A':['i'],'B':['j','k'],'C':['i'],'every':['i','j','k']}
        data=dict(matrix=r.export(),groups=groups,radius=0.,exact=ablate(r,groups),corridor=None,
                  bands=[dict(key='Y',elastic=2.,unit='GJ'),dict(key='X',elastic=1.,unit='kg')])
        a=frontier(data)
        self.assertEqual(a['keys']['A'],a['keys']['C'])
        self.assertIn(a['keys']['every'],a['all_columns'])
        cuts=a['domains']['fixed']
        self.assertEqual(cuts['order'][a['keys']['A']],['Y+'])
        self.assertEqual(cuts['order'][a['keys']['B']],['Y-'])
        for k,id in [('A','Y+'),('B','Y-')]:
            t=cuts['queries'][a['keys'][k]][id]
            self.assertAlmostEqual(t['fraction'],.5);self.assertAlmostEqual(t['amount'],1.)
        self.assertEqual(frontier(data,a),a)
        changed=deepcopy(a);changed['domains']['fixed']['order'][a['keys']['A']]=[]
        with self.assertRaises(ContractError):frontier(data,changed)
    def test_nested_subsets(self):
        from core.decouple import Envelope
        f=Envelope(['a','b'],[dict(key='sum',low=1.,high=1.,elastic=0.,normal=1.),
                                  dict(key='test',low=2.,high=2.,elastic=2.,normal=2.)])
        for mask,v in [(0,1.),(1,1.24),(2,1.38),(3,2.09)]:f.add('p',[mask%2,mask//2],mask,[1.,v])
        z=f.inspect()
        self.assertEqual(z['minimal_releases'],[['a','b']])
        self.assertAlmostEqual(z['initial'],.5);self.assertAlmostEqual(z['expanded'],0.)
        self.assertEqual(z,f.inspect(z['subsets']))
        bad=deepcopy(z['subsets']);bad['0']['minimum']=.13
        with self.assertRaises(ContractError):f.inspect(bad)
    def test_interactions(self):
        from industries.stress import stress
        rows=[line('z','汽水 250 mL'),line('y','奶茶'),line('u','绿茶 500ml'),line('f','果汁茶饮料 350ml')]
        a,s,g,b,c,l=model(rows)
        trials=sum(b.values(),[])
        init=transfer.compare(l,b,store.load(ROOT/'datasets/controls.json'))
        r=stress(l,trials,init,{})
        self.assertEqual(r['grid']['valid'],len(trials)*27)
        self.assertEqual(r,stress(l,trials,init,{},expected=r))
        for k,q in r['reference'].items():
            self.assertEqual(q['subsets']['0']['count'],init['controls'][k]['count'])
            self.assertLessEqual(q['expanded'],q['initial']+1.e-8)
