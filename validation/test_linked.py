"""Closed-form and brute-force checks for the standalone decision extensions."""
from pathlib import Path
from itertools import product
from copy import deepcopy
import sys,unittest
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions import linked_effects as L, relaxation as R

class DecisionTests(unittest.TestCase):
    def test_same_factor_cancels(self):
        q=np.array([[[[4.],[3.]]]])
        box=np.array([[[0.,2.,4.]]])
        mid,worst,gap=L.regret(q,box)
        np.testing.assert_allclose(gap,[[[[0.,0.],[4.,0.]]]])
        np.testing.assert_allclose(mid,[[[8.,6.]]])
        np.testing.assert_allclose(worst,[[0.,4.]])

    def test_corner_enumeration(self):
        rng=np.random.default_rng(1729)
        q=rng.uniform(.1,3.,(4,5,6,4))
        q[rng.random(q.shape)<.33]=0.
        box=np.sort(rng.uniform(0.,4.,(4,4,3)),axis=-1)
        mid,worst,gap=L.regret(q,box)
        for a in range(4):
            corners=np.array(list(product(*box[a,:,::2])))
            # Direct Cartesian enumeration, independent from overlap identity.
            scores=q[a]@corners.T
            target=(scores[:,None,:,:]-scores[:,:,None,:]).max(axis=-1)
            np.testing.assert_allclose(gap[a],target,atol=1.e-12)
            np.testing.assert_allclose(worst[a],target.max(axis=(0,2)),atol=1.e-12)

    def test_removed_service_is_ineligible(self):
        _,w,_=L.regret(np.array([[[[0.],[1.]]]]),np.array([[[0.,0.,0.]]]))
        self.assertTrue(np.isinf(w[0,0]))
        self.assertEqual(np.argmin(w[0]),1)

    def test_fixed_factor_stops_reversal(self):
        q=np.array([[[2.,1.]],[[2.,1.]]])
        r=np.array([[[1.,2.]],[[1.,2.]]])
        box=np.array([[[0.,1.,4.],[1.,2.,3.]],[[4.,4.,4.],[1.,2.,3.]]])
        bounds=L.contrasts(q,r,box,[(0,0)])
        np.testing.assert_allclose(bounds[0],[-3.,1.])
        self.assertEqual(bounds[2].tolist(),['both','right'])
        p=L.proof_pair(['x'],['y'],q,r,1,box,['a','b'],bounds)
        self.assertEqual(p['lo']['point'],{'a':4.,'b':3.})

    def test_tie_classes(self):
        v=L.classify(np.array([-1.,0.,1.,-1.,-1.,0.]),np.array([1.,0.,2.,-1.,0.,1.]))
        self.assertEqual(list(v),['both','tie','right','left','left_or_tie','right_or_tie'])

    def test_restrict_synchronization(self):
        x=np.array([[[1.],[4.]]]);y=np.array([[[2.],[5.]]]);z=np.array([[[1.,1.,1.]]])
        self.assertEqual(L.contrasts(x,y,z,[(0,0),(1,1)])[2][0],'left')
        self.assertEqual(L.contrasts(x,y,z,list(product(range(2),repeat=2)))[2][0],'both')

    def test_clamp_replaces_all_slots(self):
        p=dict(nodes=[['read',0],['read',1],['*',0,1]],flows={'v':dict(quantity=2)},
            limits={'cap':dict(low=0,high=10,node=2)},balances={},meters={})
        z=(p,[['t',0],['t',2]],{'t':dict(values=[1.,2.,3.])},{'t':[(1,1.),(2,3.)]},3,dict(quantities={'v':3.}))
        np.testing.assert_allclose(L.evaluate(*z)['v'],[3.,1.,9.])
        p['limits']['cap']['high']=8
        with self.assertRaises(ValueError):L.evaluate(*z)

    def test_nonfinite_or_negative(self):
        with self.assertRaises(ValueError):L.regret(np.array([[[[-.1]]]]),np.array([[[0.,1.,3.]]]))
        with self.assertRaises(ValueError):L.box_stack({'a':dict(values=[1.,3.,2.])},['a'],[{}])
        with self.assertRaises(ValueError):L.contrasts(None,None,None,[])

    def test_unsupported_physical_problem_not_zero(self):
        z=L.support([{}],{},dict(status='no_projection',reason='insufficient',scopes={}))
        self.assertEqual(z['reason'],'insufficient');self.assertEqual(z['systems'],{})

class EnvelopeTests(unittest.TestCase):
    @staticmethod
    def problem():
        # x + y = 1, y <= 0.2 + r, so min(x) = max(0,0.8-r).
        return dict(labels=['x','y'],rows=['a','b','c'],matrix=[[1,1],[-1,-1],[0,1]],
                    rhs=[1,-1,.2],elastic=[0,0,1])
    def test_piecewise(self):
        p=R.Program(self.problem());t=p.curve(['x'],[0.,1.])
        np.testing.assert_allclose([v['r'] for v in t['points']],[0.,.8,1.])
        np.testing.assert_allclose([v['value'] for v in t['points']],[.8,0.,0.],atol=1.e-12)
        self.assertLess(t['max_gap'],1.e-10)
    def test_nested_subset(self):
        p=self.problem();s=deepcopy(p);s['labels']=['x'];s['matrix']=[[1],[-1],[0]]
        self.assertTrue(R.project(p,s));self.assertFalse(R.project(s,p))
        s['rhs'][0]=2.;self.assertFalse(R.project(p,s))
        s['rhs'][0]=1.;s['matrix'][2][0]=1;self.assertFalse(R.project(p,s))
    def test_repeated_activity_is_substitutable(self):
        p=self.problem()
        p['labels'].append('copy')
        for row in p['matrix']:row.append(row[0])
        z=R.Program(p)
        self.assertAlmostEqual(z.curve(['x'],[0.])['points'][0]['value'],0.)
        self.assertAlmostEqual(z.curve(['x','copy'],[0.])['points'][0]['value'],.8)
    def test_bad_domain(self):
        p=self.problem()
        with self.assertRaises(ValueError):R.Program(p).curve(['x'],[-.2,0.])
        p['elastic'][-1]=-1
        with self.assertRaises(ValueError):R.Program(p)

if __name__=='__main__':unittest.main()
