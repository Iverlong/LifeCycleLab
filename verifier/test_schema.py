"""Cross-domain negative controls for the adapter, reconstruction and stress checks."""
import copy
from pathlib import Path
import tempfile
import unittest
import numpy as np
from .tables import keyed, mapped, step, document, path_from_fields, period_rules
from .facts import Journal, Source, Insufficient
from .matrix import reconstruct
from .stress import explicit_reversals, contributions, adjoint


def toy():
    def port(i,j):
        return dict(instanceId=i,exchangeId=j)
    def exchange(k,name,kind,qty=1,direction="Output",unit="kg"):
        return dict(id=k,flow=dict(id=name,version="a"),kind=kind,direction=direction,unit=unit,amount=qty)
    a=exchange("0","finished","Product flow",unit="piece")
    i=exchange("1","clay","Product flow",qty=.75,direction="Input")
    b=exchange("0","clay","Product flow",qty=2.)
    g=exchange("1","gas","Elementary flow",qty=5.)
    sub=dict(instances=[dict(id="x",referenceExchangeId="0",exchanges=[a,i]),
                        dict(id="y",referenceExchangeId="0",exchanges=[b,g])],
             connections=[dict(supplier=port("y","0"),consumer=port("x","1"))])
    views=[dict(port=port(k,"0"),flow=t["flow"],unit=t["unit"],pivot=t["amount"])for k,t in (("x",a),("y",b))]
    num=dict(views=views,inventoryAxes=[dict(flow=g["flow"],unit="kg",direction="Output")],
             methodAxes=[dict(id="f",version="1",unit="Q")],a=[[0,0],[.75,0]],b=[[0,2.5]],c=[[4.]],y=[1.,0])
    cf=dict(method=dict(id="f",version="1"),flows=dict(g=dict(**g["flow"],unit="kg",direction="Output",cf=4)))
    return dict(model=sub,numeric=num),cf


class TestAdapter(unittest.TestCase):
    def test_port_triangle(self):
        p,c=toy()
        self.assertFalse(reconstruct(p,c)["conflicts"])
        for k,i,j in [("a",1,0),("b",0,1),("c",0,0)]:
            data=copy.deepcopy(p)
            data["numeric"][k][i][j]*=2
            delta=reconstruct(data,c)["conflicts"]
            self.assertEqual([(d["matrix"],d["row"],d["column"])for d in delta],[(k,i,j)])
        p["model"]["instances"][1]["exchanges"][0]["allocations"]=[{}]
        self.assertRaises(Insufficient,reconstruct,p,c)

    def test_adjoint_cyclic(self):
        p,_=toy()
        p["numeric"]["a"][0][1]=.3
        r=adjoint(p,"f@1")
        for d in r["nonadditive_links"]:
            z=copy.deepcopy(p)
            z["numeric"]["a"][d["row"]][d["column"]]+=1.e-7
            fd=(adjoint(z,"f@1")["total"]-r["total"])/1.e-7
            self.assertAlmostEqual(d['derivative'],fd,places=4)
        self.assertAlmostEqual(sum(r["contributions"]),r["total"])

    def test_schema_no_execution(self):
        with tempfile.TemporaryDirectory() as d:
            src=Source(d)
            (Path(d)/"s.csv").write_bytes(b"item,vol,unit\na,0,L\nb,,g\n")
            rows=list(mapped(src,dict(path="s.csv",fields=dict(subject="item",raw="vol"),paths=dict(location="d/{subject}/v.json"))))
            self.assertEqual(rows[0]["raw"],"0")
            self.assertIsNone(rows[1]["raw"])
            self.assertEqual(rows[0]["location"],"d/a/v.json")
            self.assertRaises(Insufficient,keyed,rows+rows[:1],["subject"])
            self.assertRaises(Insufficient,path_from_fields,"{x}",{"x":"../a"})
            self.assertRaises(Insufficient,path_from_fields,"{x.__class__}",{"x":1})
            (Path(d)/"r.yaml").write_bytes(b"entries:\n  - unit: EUR\n    allocation_allowed: false\n    reported: {a: 200}\n")
            rules=period_rules(src,dict(path="r.yaml",items=["entries"],by_category=["reported"]))
            self.assertIsNone(rules[0]["canonical"])
            self.assertIs(rules[0]["allocation_permission"],False)
            (Path(d)/"s.yaml").write_bytes(b"a: 1\na: 2\n")
            self.assertRaises(Insufficient,document,src,"s.yaml")
        self.assertEqual(step("2.0010"),5e-5)

    def test_shared_only_if_claimed(self):
        j=Journal()
        points=[dict(subject=i,ref=f"q#{i}{s}",family="dry",basis="kg",scenario=s,value=v,comparable=True)
                for i,s,v in [("x","low",5),("x","high",7),("x","base",6),("y","base",6),("y","low",4),("y","high",8)]]
        explicit_reversals(j,points)
        self.assertEqual(j.metrics["explicit_state_flips"],1)
        points[-1]["basis"]="L"
        j=Journal()
        explicit_reversals(j,points)
        self.assertFalse(j.findings)
        points[-1]["basis"]="kg"
        j=Journal()
        explicit_reversals(j,points+[points[-1]])
        self.assertFalse(j.findings)  # non-injective case

    def test_ledger_sign_and_rounding(self):
        j=Journal()
        rows=[dict(key=k,factor_key="r",context="u",denominator="h",activity=3,ef=v,contribution=w,c_error=.005,ref="src#"+k)
              for k,v,w in [("a",.333,1.),("b",.3,.7)]]
        link={k:dict(subject=k,ref="exp#"+k,complete_ledger=True,value=v)for k,v in [("a",1.),("b",.9)]}
        contributions(j,rows,link)
        self.assertEqual({f["code"] for f in j.findings},{"COEFFICIENT_PRODUCT","CONTRIBUTION_SUM","DRIVER_DISAGREEMENT"})
        self.assertEqual(j.metrics["shared_ledger_parameters"],1)
        self.assertEqual(j.proofs["ledger_drivers"][0]["rows"][0]["d_result_d_ef"],3)


if __name__=="__main__":
    unittest.main()
