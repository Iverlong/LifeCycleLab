"""Independent synthetic controls and model-to-port tests."""
from pathlib import Path
import sys,json,unittest,itertools,os,tempfile,math
from copy import deepcopy
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from industries import food
from industries.profile import spec
from industries.factory import library
from core.contract import ContractError
from core.denominator import reconcile
from core.propagate import interventions
from runtime import tidas
from runtime.reconcile import readback


def source():
    l=library(json.loads((ROOT/'datasets/background.json').read_bytes()),tidas.METHOD_ID)
    l.source('sample',locator='fixture',basis='synthetic',permission='local',limitations='not observed')
    return l


def line(i,title,**fields):
    return dict(id=str(i),name=title,group=fields.pop('group','other'),fields=fields,annual=True,
                level='sku',unavailable=0,sources=['sample'])


def model(rows):
    lib=source()
    table={r['id']:r for r in rows}
    a,s,g=food.plan(table)
    b,c=food.run(lib,a,s)
    return a,s,g,b,c,lib


def point(b,k,**kw):
    return next(c for c in b[k]if all(c['point'].get(n)==v for n,v in kw.items()))


def base(b,k):
    return next(c for c in b[k]if c['reference'])


class FoodContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rows=[line(i,t)for i,t in enumerate(["常温纯牛奶 250mL","巴氏鲜奶 950mL","发酵乳低温 180g","酸奶 100克","脱脂纯牛奶 1L","含乳饮料 125mL","固体奶酪 25克","奶粉 800 g","冰淇淋 60克","稀奶油 500mL","无糖碳酸汽水 330mL 铝罐","高糖气泡饮料 2 L","果汁饮料 450ml","餐饮装 纯净水","矿泉水 玻璃瓶","冷藏鲜榨果汁","原味奶茶 500ml","牛乳奶粉"])]
        cls.a,cls.s,cls.g,cls.b,cls.c,cls.lib=model(cls.rows)
    def test_coverage(self):
        self.assertFalse(self.g)
        for k,v in self.b.items():
            self.assertEqual(len(v),self.c[k]['planned'])
            self.assertEqual(len(v),len({x['case']for x in v}))
            self.assertEqual(sum(x['reference']for x in v),1)
            for x in v:
                self.assertAlmostEqual(sum(t['impact']for t in x['terms']),x['impact'])
                q=x['meters']
                self.assertAlmostEqual(q['product']+q['pack_gross'],q['dispatch_mass']+q['pack_scrap'])
                self.assertAlmostEqual(q['water'],q['municipal']+q['nonmunicipal'])
                self.assertAlmostEqual(q['product'],x['balances']['product'][1]-x['meters']['batch']+q['product'])
    def test_density(self):
        for k,i in self.a.items():
            for c in self.b[k]:
                if i.unit=='piece':self.assertAlmostEqual(c['meters']['units'],1.)
                self.assertAlmostEqual(c['meters']['product'if i.equivalent_unit=='kg'else'volume'],i.equivalent)
        # Volume-labelled fatty liquid whose pack model uses kg must not create a fractional package.
        self.assertEqual(self.a['9'].equivalent_unit,'L')
        self.assertAlmostEqual(base(self.b,'9')['meters']['units'],1.)
    def test_fat_balance(self):
        for k in ('0','4','6','7','9'):
            for c in self.b[k]:
                q=c['meters']
                self.assertGreater(q['raw_milk'],0.)
                self.assertLessEqual(q['farm_accounted'],q['farm_basis']+1.e-10)
                if c['point']['path']=='unadjusted':
                    self.assertAlmostEqual(q['farm_basis'],q['raw_milk'])
                else:self.assertAlmostEqual(q['farm_basis'],.337*q['raw_milk']+11.6*q['fat_in']+6*q['protein_in'])
        k='7'
        for v in self.b[k]:
            q=v['meters'];self.assertAlmostEqual(q['raw_milk'],q['batch']+q['concentration']+q['spray'])
    def test_coproduct(self):
        for k in ('6','4','9','15'):
            n=point(self.b,k,path='wet',recipe='central',package='central')
            f=base(self.b,k)
            self.assertLess(n['impact'],f['impact'])
            for j in ('product','plant_electricity','sewer','raw_milk','water','joint_output','pack_gross'):
                self.assertAlmostEqual(n['meters'][j],f['meters'][j])
    def test_reuse(self):
        v=[point(self.b,'13',recipe='central',package='central',path=p)['meters']
           for p in ('sewer','separate','public','reuse')]
        orig,sep,town,recycle=v
        self.assertAlmostEqual(orig['sewer'],sep['sewer']+sep['clear'])
        self.assertAlmostEqual(orig['water'],town['water'])
        self.assertAlmostEqual(town['municipal'],town['cleaning'])
        self.assertAlmostEqual(orig['water']-recycle['water'],recycle['returned'])
        self.assertAlmostEqual(orig['sewer']-recycle['sewer'],recycle['returned'])
    def test_raw_elec(self):
        # Source electricity on film and gas is upstream; plant meters must not include it.
        f=base(self.b,'10')
        self.assertNotIn('sugar',f['coefficients'])
        self.assertIn('can',f['coefficients'])
        self.assertGreater(f['coefficients']['power'],f['meters']['plant_electricity'])
        v=base(self.b,'16')
        self.assertIn('milk',v['coefficients']);self.assertIn('tea',v['coefficients'])
    def test_generic_labels(self):
        self.assertEqual(spec(line(1,'苏打天然水饮品',group='其他饮品'))[1]['route'],'flavoured')
        self.assertEqual(spec(line(2,'含气风味饮料'))[1]['route'],'carbonated')
        self.assertEqual(spec(line(3,'柠檬汁饮料'))[1]['route'],'fruitdrink')
        self.assertEqual(spec(line(4,'无糖茶饮料 0糖 500毫升'))[0].equivalent,.5)
        self.assertEqual(spec(line(5,'酸奶 200g × 12杯'))[0].equivalent,.2)
        self.assertFalse(spec(line(6,'纯净水 300ml/500ml'))[1]['explicit'])
        self.assertFalse(spec(line(7,'牛奶 每100ml蛋白质3.5g'))[1]['explicit'])
        with self.assertRaises(ContractError):spec(line(8,'其它商品'))
    def test_multiple_formats(self):
        row=line('x','黑咖啡')
        row.update(supplements=[dict(status='index',source='sample',features=dict(container='can',net_volume=.3))])
        a,s,g,b,c,l=model([row])
        self.assertEqual(a['x'].unit,'L')
        self.assertFalse('can'in base(b,'x')['coefficients'])
        alt=[t for t in b['x']if 'can'in t['coefficients']]
        self.assertTrue(alt)
        for t in alt:self.assertAlmostEqual(t['meters']['units'],1/.3)
        row['name']+=' 400ml'
        self.assertTrue(spec(row)[1]['rejected'])
    def test_boundary_calculation(self):
        metrics=[dict(id=k,amount=v,step=step,multiplier=1.,rate=z,halfwidth=.5)for k,v,z,step in [('a',60,1.2,.1),('b',90,1.8,.1)]]
        out=reconcile(metrics);self.assertTrue(out['fixed']['nearest']['compatible'])
        metrics[0]['rate']=1.4
        self.assertFalse(reconcile(metrics)['fixed']['nearest']['compatible'])
    def test_requests_stable(self):
        q=base(self.b,'1')
        v=tidas._request(q);self.assertFalse(v['allowRemoteLookup'])
        power=[a for a in tidas.ports(q)if a['source']=='power']
        self.assertEqual(len(power),1)
        self.assertAlmostEqual(sum(power[0]['totals'].values()),q['coefficients']['power'])
    @unittest.skipUnless(os.environ.get('CHECK_NATIVE')=='1','separate offline execution')
    def test_native(self):
        with tempfile.TemporaryDirectory() as tmp:
            cases=[base(self.b,k)for k in self.b]
            v=tidas.solve_many(cases,tmp);index={}
            for c in cases:
                d=readback(Path(tmp)/c['case'],c,providers=index)
                self.assertAlmostEqual(d['native'],c['impact'])
            mutated=deepcopy(cases[0]);mutated['terms'][0]['quantity']*=2
            with self.assertRaises(ContractError):readback(Path(tmp)/mutated['case'],mutated)
if __name__=='__main__':unittest.main()

