"""Grouped nonnegative observation tests on synthetic examples."""
import sys,unittest,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.conflict_sets import boundaries,classify,union,Incidence

def row(col,key,reading,group):
    return dict(key=key,column=col,low=reading,high=reading,normal=reading or 1.,group=group)

class ConflictTests(unittest.TestCase):
    def test_all_small_oracles(self):
        for fail in itertools.product((False,True),repeat=7):
            cube=(False,*fail)
            if any(a&b==a and cube[a]and not cube[b]for a in range(8)for b in range(8)):
                with self.assertRaises(ValueError):boundaries(cube)
                continue
            result=classify(3,lambda m:dict(fail=cube[m]))
            for i in range(8):
                self.assertEqual(any(i&t==t for t in result['inconsistent']),cube[i])
                self.assertEqual(any(i|t==t for t in result['maximal']),not cube[i])
            for i in result['recheck']:
                self.assertFalse(cube[7^i])
                self.assertTrue(all(cube[7^j] for j in range(8)if j!=i and i&j==j))
    def test_conditional_limits(self):
        q=Incidence([row(0,'n',1,None),row(1,'x',.9,'x'),row(2,'y',.2,'y')],
                     ['one','two'],[[1,1],[1,0],[0,1]])
        r=q.diagnose(ranges=True)
        self.assertEqual(r['inconsistent'],[3]);self.assertEqual(r['recheck'],[1,2])
        self.assertAlmostEqual(r['ranges']['x']['low'],.8)
        self.assertAlmostEqual(r['ranges']['y']['high'],.1)
    def test_linked_basis(self):
        data=[[1,1],[1,1],[2,3]]
        names=['a','b']
        fixed=Incidence([row(0,'n',1,None),row(1,'d',1,'d'),row(2,'z',4,'z')],names,data)
        linked=Incidence([row(0,'n',1,'d'),row(1,'d',1,'d'),row(2,'z',4,'z')],names,data)
        self.assertEqual(fixed.diagnose()['inconsistent'],[2])
        self.assertEqual(linked.diagnose()['inconsistent'],[3])
    def test_union_is_not_mixing(self):
        o=[row(0,'n',1,None),row(1,'d',1,'d')]
        m=Incidence(o,['a','b'],[[1,1],[0,2]]).diagnose()
        u=union([Incidence(o,['x'],[[1],[x]]).diagnose()for x in [0,2]],1)
        self.assertFalse(m['inconsistent']);self.assertEqual(u['inconsistent'],[1])
    def test_redundant_and_zero(self):
        obs=[row(0,'v',2,'v'),row(0,'u',2,'u'),row(1,'w',1,'w')]
        q=Incidence(obs,['a','b'],[[1,1],[0,0]]).diagnose()
        self.assertEqual(q['groups'],['u','v','w'])
        self.assertEqual(q['inconsistent'],[4]);self.assertEqual(q['maximal'],[3])
        self.assertEqual(Incidence([row(0,'a',1,None)],['x'],[[1]]).diagnose()['maximal'],[0])
    def test_invalid(self):
        for x in (float('nan'),-2,float('inf')):
            with self.assertRaises(ValueError):Incidence([row(0,'t',1,'q')],['i'],[[x]])
        with self.assertRaises(ValueError):Incidence([row(0,'x',1,None)],['i'],[[0]]).diagnose()
        with self.assertRaises(ValueError):classify(15,None)
if __name__=='__main__':unittest.main()
