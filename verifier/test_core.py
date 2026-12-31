"""Synthetic controls from unrelated product types. No historical enterprise fixtures."""
import tempfile
import unittest
from pathlib import Path
from .facts import Source, Journal, Insufficient, as_unit, ERROR, QUESTION, GAP, json_bytes, unit
from .coupling import paired_bounds, propagation, analyze_joint, joint_test, portfolio
from .replay import native
from .checks import check_catalog, check_balances, evidence


class Discipline(unittest.TestCase):
    def test_never_guess_density(self):
        self.assertAlmostEqual(as_unit(7,'g','kg'),.007)
        self.assertEqual(as_unit(1,'MWh','MJ'),3600)
        self.assertRaises(Insufficient,as_unit,8,'L','kg')
        self.assertRaises(Insufficient,as_unit,2,'kg','m2')
        self.assertRaises(Insufficient,unit,'mWh')
        self.assertRaises(Insufficient,as_unit,None,'L','L')
        self.assertRaises(Insufficient,as_unit,float("inf"),'L','L')

    def test_immutable(self):
        with tempfile.TemporaryDirectory() as folder:
            src=Source(folder)
            f=Path(folder)/"a.csv"
            f.write_bytes(b'id,a\n1,5\n')
            self.assertEqual(list(src.rows("a.csv"))[0][0],"a.csv#line=2")
            f.write_bytes(b"id,a\n1,6\n")
            self.assertRaises(Insufficient,src.verify)
            self.assertRaises(Insufficient,src.read,'../a.csv')
            self.assertRaises(Insufficient,src.read,'run.py')
            self.assertRaises(Insufficient,json_bytes,b'{"a":2,"a":3}')

    def test_cycle(self):
        self.assertEqual(propagation({'m':['a','b'],'b':['m','d']},['m']),['a','b','d','m'])

    def test_process_not_trade_name(self):
        src=[dict(subject='t',name='Dark Indigo',ref='roster:3',packaging='纸盒',amount=3,unit='kg')]
        item=[dict(subject='t',name='new marketing label',ref='policy:4',packaging='纸盒',amount=3000,unit='g',per_piece=True,has_model=True)]
        j=Journal()
        check_catalog(j,src,item)
        self.assertFalse(j.findings)
        item[0].update(packaging='袋装',amount=2)
        src[0].update(requirements=[dict(key="dye",required=True,ref="tech:2",field="steps")])
        check_catalog(j,src,item)
        self.assertEqual({t['code']for t in j.findings},{'PACK_FORM','NET_QUANTITY','INPUT_SPECIFICATION'})
        self.assertEqual({t['status']for t in j.findings},{QUESTION})

    def test_evidence(self):
        src={"x":dict(ref="doc:2",allowed_site=["Alpha"],compute=False)}
        j=Journal()
        use=dict(subject='a',site='Beta',source='x',ref='inventory:2')
        evidence(j,[use],src)
        self.assertFalse(j.findings)
        evidence(j,[dict(use,direct_use=True)],src)
        self.assertEqual({i['status']for i in j.findings},{ERROR,QUESTION})

    def test_scope(self):
        t=dict(subjects=['i'],ref='in:2',unit='kg',scope='line X',complete=True,flows=[
            dict(scope='line X',direction='input',unit='kg',amount=1),
            dict(scope='line X',direction='output',unit='g',amount=850),
            dict(scope='line X',direction='output',unit='g',amount=150)])
        j=Journal()
        check_balances(j,[t])
        self.assertFalse(j.findings)
        t['flows'][2]['amount']=60
        check_balances(j,[t])
        self.assertEqual(j.findings[-1]['status'],ERROR)
        t['flows'][2].update(scope='line Y')
        check_balances(j,[t])
        self.assertEqual(j.findings[-1]['status'],GAP)

    def test_shared_counterexample(self):
        z=paired_bounds(dict(x=1,y=1),dict(x=1,t=1),dict(x={'values':[0,100,300]},y={'values':[2,4,6]},t={'values':[3,3,3]}))
        self.assertEqual(z['cancels'],['x'])
        self.assertEqual(z['low']['delta'],-1)
        self.assertEqual(z['high']['delta'],3)
        self.assertTrue(z["changes_sign"])
        self.assertFalse(paired_bounds({'x':2},{'x':1},{'x':{'values':[1,3,7]}})['changes_sign'])

    def test_joint_inequality(self):
        obs=dict(scope='plant',unit='kg',complete=True,min=10,max=10,coeff={'u':1,'v':1},ref="s:2")
        blk=dict(scope='plant',unit='kg',ref="m:2",subjects=['u','v'],constraints=[obs],
                 variables={'u':dict(min=0,max=8000,unit='g',scope='plant'),'v':dict(min=3,max=4,unit='kg',scope='plant')})
        z=joint_test(blk)
        self.assertAlmostEqual(z["ranges"]["u"][0],6)
        self.assertAlmostEqual(z["ranges"]["u"][1],7)
        self.assertEqual(joint_test(blk,[0])["ranges"]["u"][0],0)
        obs.update(min=15,max=15)
        j=Journal()
        analyze_joint(j,[blk])
        self.assertFalse(j.proofs['joint'][0]['proof']["feasible"])
        self.assertEqual(j.findings[0]['evidence']['removed_restores'],['s:2'])
        obs['scope']='different'
        analyze_joint(j,[blk])
        self.assertEqual(j.findings[-1]['status'],GAP)

    def test_solve_and_detect(self):
        pre={"modelHash":"000","numeric":dict(a=[[0.,.5],[0.,0.]],b=[[3.,7.]],c=[[2.]],y=[0.,2.],
                views=[{},{}],inventoryAxes=[{}],methodAxes=[dict(id="cl",version="r",unit="u")])}
        calc=dict(modelHash="000",preparedArtifactSha256="xx",completeLciaScores=True,x=[1,2],g=[17],h=[34])
        z=native(pre,calc,raw_digest="xx")
        self.assertFalse(z['issues'])
        self.assertEqual(z["impacts"][0]["amount"],34.)
        z=native(pre,dict(calc,x=[2,2],h=[33]),raw_digest="vv")
        self.assertEqual({i[0] for i in z["issues"]},{"DIGEST","EQUATION_X","EQUATION_G","EQUATION_H"})

if __name__ == '__main__':
    unittest.main()
