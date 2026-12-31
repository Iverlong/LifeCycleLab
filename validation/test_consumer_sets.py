"""Checks of equivalence-class compression and product floor certificates."""
from pathlib import Path
import sys,unittest,math,itertools
import numpy as np
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.consumer_sets import Bound,Pool,mask_sets
def instance(size=5):
    x=object.__new__(Pool)
    x.lp=Bound(dict(rows=['max','min','water-','water+'],rhs=[1,-1,-.8,.8],elastic=[0.,0.,1.,1.]))
    x.basis=[x.lp.register(v)for v in [(1.,-1.,0.,0.),(1.,-1.,-1.,1.),(1.,-1.,-2.,2.)]]
    x.proofs={};x.cache={};x.floors={};x.previous=.01;x.payload={'buffer':1.e-5}
    x.baseline={str(j):(x.basis[1],)for j in range(size)}
    x.baseline['fixed']=(x.basis[0],)
    return x
def value(p,q,field='near'):
    c=p.proofs[q]
    return {k:p.lp.evidence[j]['value']for k,j in c[field].items()if p.lp.evidence[j]['value']>1.e-9}
class Subsets(unittest.TestCase):
    def test_singleton_changes_owner(self):
        p=instance(2);initial=p.analyze(p.baseline)
        self.assertEqual(set(value(p,initial)),{'fixed'})
        entry=p.analyze({**p.baseline,'0':(p.basis[0],)})
        self.assertAlmostEqual(value(p,entry)['1'],.8)
        self.assertNotIn('0',value(p,entry))
        revised=p.analyze({k:(p.basis[0],)for k in p.baseline})
        self.assertAlmostEqual(p.proofs[revised]['value'],.8)
        self.assertIsNone(p.proofs[revised]['prior'])
    def test_all_assignments(self):
        for n in range(1,8):
            p=instance(n);covered=0
            for lo,hi in mask_sets(n):
                expected=None
                for num in range(lo,hi+1):
                    for subset in itertools.combinations(range(n),num):
                        data={**p.baseline,**{str(i):(p.basis[2],) for i in subset}}
                        test=p.analyze(data);x=p.proofs[test];positive=value(p,test)
                        # Permuting owners may relabel a singleton, never its floor.
                        signature=(round(x['value'],9),sorted(round(v,9)for v in positive.values()))
                        if expected is None:expected=signature
                        self.assertEqual(signature,expected);covered+=1
            self.assertEqual(covered,2**n-1)
    def test_only_shared_columns_can_be_reassigned(self):
        p=instance(2)
        result=p.analyze({'a':(p.basis[0],p.basis[1]),'b':(p.basis[0],)})
        self.assertAlmostEqual(value(p,result)['a'],.8)
        self.assertNotIn('b',value(p,result))
    def test_no_empty_set(self):
        with self.assertRaises(ValueError):mask_sets(0)
    def test_minimum_does_not_imply_prior_feasibility(self):
        p=instance(2);new=p.analyze({'a':(p.basis[2],)})
        self.assertAlmostEqual(p.proofs[new]['value'],1.2)
        self.assertIsNone(p.proofs[new]['prior'])
        self.assertAlmostEqual(value(p,new)['a'],1.)

if __name__=='__main__':unittest.main()
