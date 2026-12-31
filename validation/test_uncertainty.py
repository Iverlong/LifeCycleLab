"""Contract tests for the optional uncertainty analysis. No company data required."""
import math,tempfile,unittest,sys
from pathlib import Path
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions import propagation as ext

def plan(variance=(.12,.04)):
    v=[dict(key=str(j),table='parameters',unit='kg',source='generated test case',log_variance=z)
       for j,z in enumerate(variance)]
    return dict(schema='joint-multipliers/1',scope='component_only',basis='synthetic',
                variables=v,seed=99,scrambles=4,power=9)
class PropagationTests(unittest.TestCase):
    def test_one_shared_source_cancels(self):
        law=ext.Law(plan())
        p={0:4.,1:3.};q={0:3.,1:3.}
        self.assertEqual(law.stats(ext.plus(p,q,-1.)),(1.,0.))
        self.assertGreater(sum(law.stats(t)[1]**2 for t in (p,q)),0.)
        np.testing.assert_allclose(law.draws(p)-law.draws(q),1.,atol=1.e-12)
    def test_analytic_cross_term(self):
        x=ext.times({0:1.,1:1.},{0:2.,2:4.})
        self.assertEqual(x,{0:2.,1:2.,2:4.,3:4.})
        a=ext.Law(plan());m,s=a.stats({3:1.})
        self.assertAlmostEqual(m,math.exp(.08))
        self.assertAlmostEqual(s**2,math.exp(.16)*math.expm1(.16))
        y=a.draws(x)
        np.testing.assert_allclose(y,(1+a.points[:,0])*(2+4*a.points[:,1]))
    def test_correlated_logs(self):
        cfg=plan((.08,.08));cfg['correlation']=[[1,-1],[-1,1]]
        law=ext.Law(cfg)
        self.assertAlmostEqual(law.stats({3:1.})[1],0.)
        np.testing.assert_allclose(law.draws({3:1.}),1.,atol=1.e-10)
        cfg['correlation']=[[1,1],[1,1]]
        law=ext.Law(cfg)
        self.assertAlmostEqual(law.stats({1:2.,2:-2.})[1],0.)
        cfg['correlation']=[[1,2],[2,1]]
        with self.assertRaises(ValueError):ext.Law(cfg)
    def test_reject_invalid_input(self):
        for foo in (dict(scope='unknown'),dict(basis='  '),dict(seed=-1),dict(scrambles=0),dict(power=25)):
            with self.assertRaises(ValueError):ext.Law({**plan(),**foo})
        for v in (float('nan'),-1.,True):
            with self.assertRaises(ValueError):ext.Law(plan((v,)))
        cfg=plan();cfg['variables'][1]['key']=cfg['variables'][0]['key']
        with self.assertRaises(ValueError):ext.Law(cfg)
    def test_unsound_transformations_fail(self):
        a={1:2.};b={2:3.}
        for op,c in ((ext.piece,b),(ext.ratio,b),(ext.power,{0:.5}),(ext.times,a)):
            with self.assertRaises(ValueError):op(a,c)
        self.assertEqual(ext.piece(a,ext.scale(a,2.)),a)
        self.assertEqual(ext.piece(a,ext.scale(a,2.),False),ext.scale(a,2.))
        with self.assertRaises(ValueError):ext.evaluate([['read',-1]],[a])
        with self.assertRaises(ValueError):ext.evaluate([['num',2],['*',0,1]],[a])
    def test_two_indispensable_shifts(self):
        law=ext.Law(plan())
        p={0:-3.,3:1.}
        box={0:(.5,2.),1:(.5,2.)}
        result=ext.displacement(p,box,law)
        self.assertAlmostEqual(result['fraction_high'],math.sqrt(3.)-1.,places=10)
        self.assertEqual([a['index']for a in result['minimal_sets']],[[0,1]])
        self.assertAlmostEqual(ext.evaluate_point(p,result['first_tie']),0.,places=9)
        opposite=ext.displacement(ext.scale(p,-1.),box,law)
        self.assertAlmostEqual(opposite['fraction_high'],result['fraction_high'])
    def test_two_singleton_alternatives(self):
        law=ext.Law(plan())
        p={0:2.5,1:-1.,2:-1.}
        r=ext.displacement(p,{0:(.8,2.),1:(.7,2.)},law)
        self.assertEqual([s['index']for s in r['minimal_sets']],[[0],[1]])
        self.assertAlmostEqual(r['fraction_high'],.25)
    def test_same_key_has_intersection(self):
        windows=ext.combine({0:(1.,2.),1:(.9,1.1)},{0:(.6,1.)})
        self.assertEqual(windows[0],(1.,1.))
        with self.assertRaises(ValueError):ext.combine({0:(.25,.8)},{0:(1.,1.)})
    def test_reproducibility(self):
        a=ext.Law(plan());b=ext.Law(plan())
        self.assertEqual(a.hash,b.hash)
        self.assertNotEqual(a.hash,ext.Law({**plan(),'seed':7}).hash)
        self.assertAlmostEqual(ext.Law(plan((0.,))).stats({1:5.})[1],0.)
    def test_no_duplicate_fields(self):
        with tempfile.TemporaryDirectory()as f:
            path=Path(f)/'x';path.write_bytes(b'{"a":1,"a":0}')
            with self.assertRaises(ValueError):ext.load(path)
if __name__=='__main__':unittest.main()
