"""Numerical failures must neither change a single row nor imply a scientific conclusion."""
from pathlib import Path
import sys,unittest
from unittest.mock import patch
from types import SimpleNamespace
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from core import polytope as lp
from core.contract import ContractError

class Recovery(unittest.TestCase):
    def setUp(self):
        self.p=lp.Region(['z'])
        self.p.interval('dispatch',[1.],1.,3.)
        self.unknown=SimpleNamespace(success=False,status=4,message='no conclusion')
    def test_unknown_feasible(self):
        raw=lp.linprog
        ok=raw([1.],A_ub=self.p.array()[0],b_ub=self.p.array()[1],method='highs')
        with patch.object(lp,'linprog',side_effect=[self.unknown,ok]) as s:
            a=self.p.solve([1.])
        self.assertTrue(a['feasible'])
        self.assertAlmostEqual(a['value'],1.)
        self.assertEqual([t['status']for t in a['retries']],[4,0])
        self.assertFalse(s.call_args.kwargs['options']['presolve'])
        for call in s.call_args_list:
            np.testing.assert_array_equal(call.kwargs['A_ub'],self.p.array()[0])
            np.testing.assert_array_equal(call.kwargs['b_ub'],self.p.array()[1])
            np.testing.assert_array_equal(call.args[0],np.ones(1))
    def test_bad_witness_recovered(self):
        raw=lp.linprog
        a,b=self.p.array()
        invalid=raw([1.],A_ub=a,b_ub=b,method='highs')
        invalid.x[0]=-3.
        with patch.object(lp,'linprog',side_effect=[invalid,raw([1.],A_ub=a,b_ub=b,method='highs')]):
            ok=self.p.solve([1.])
        self.assertEqual(len(ok['retries']),2)
        self.assertEqual(ok['solution'],{'z':1.})
    def test_disjoint(self):
        self.p.row('cap',[1.],.2)
        raw=lp.linprog
        tok=iter([True,False,True])
        def sometimes(*args,**opts):
            if next(tok,False):return self.unknown
            return raw(*args,**opts)
        with patch.object(lp,'linprog',side_effect=sometimes):out=self.p.solve()
        self.assertFalse(out['feasible'])
        self.assertEqual(len(out['retries']),2)
        self.assertFalse(out['alternative']['presolve'])
        self.assertLess(self.p.verify(out,[0.]),5.e-8)
    def test_unknown_persists(self):
        with patch.object(lp,'linprog',return_value=self.unknown) as f:
            with self.assertRaises(ContractError):self.p.solve()
            self.assertEqual(f.call_count,6)
    def test_unbounded(self):
        obj=lp.Region(['z']);obj.row('quota',[-1.],-1.)
        with self.assertRaises(ContractError):obj.solve([-1.])
    def test_fake_infeasible(self):
        fake=SimpleNamespace(status=2,success=False,message='infeasible')
        with patch.object(lp,'linprog',return_value=fake):
            with self.assertRaises(ContractError):self.p.solve()
    def test_status_independent_alternative(self):
        self.p.row('cap',[1.],0.)
        real=lp.linprog;calls=[]
        def alternate(cost,**kw):
            calls.append(len(cost))
            if len(cost)==1:return self.unknown
            return real(cost,**kw)
        with patch.object(lp,'linprog',side_effect=alternate):
            ans=self.p.solve()
        self.assertFalse(ans['feasible'])
        self.assertEqual(calls,[1,1,1,3])
        self.assertLess(self.p.verify(ans,[0.]),1e-9)
    def test_identical_columns_expanded(self):
        p=lp.Region(['z','z2','r']);p.interval('dispatch',[1.,1.,.5],1.,3.)
        real=lp.linprog
        def restricted(cost,**kw):
            if len(cost)==3:return self.unknown
            return real(cost,**kw)
        with patch.object(lp,'linprog',side_effect=restricted):
            ans=p.solve([1.,1.,3.])
        self.assertTrue(ans['feasible'])
        self.assertAlmostEqual(ans['value'],1.)
        self.assertEqual(ans['retries'][-1]['columns'],2)
        self.assertLess(p.verify(ans,[1.,1.,3.]),1e-9)
    def test_same_technology_different_cost(self):
        p=lp.Region(['z','z2','r']);p.interval('dispatch',[1.,1.,.5],1.,3.)
        real=lp.linprog
        def restricted(cost,**kw):
            if len(cost)==3:return self.unknown
            return real(cost,**kw)
        with patch.object(lp,'linprog',side_effect=restricted):
            with self.assertRaises(ContractError):p.solve([1.,.5,3.])
    def test_deletion_of_impossible_parent(self):
        p=lp.Region(['a','b']);p.interval('dispatch',[1.,1.],1.,2.);p.row('hour',[1.,2.],.5,elastic=1.)
        groups={'route':['b'],'all':['a','b']}
        z=lp.ablate(p,groups);lp.check_deletions(p,groups,z)
        for k,sub in groups.items():
            deleted=z['levels'][k]['deleted']
            self.assertEqual(deleted['inherited'],'unrestricted')
            self.assertFalse(z['scores'][k]['needed'])
            alt=p.extend();alt.row('~off',[float(label in sub)for label in p.labels],0.)
            self.assertFalse(alt.solve()['feasible'])
            self.assertLess(alt.verify(deleted,[0.,0.]),1e-9)
