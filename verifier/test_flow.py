"""Independent negative controls for the complete numerical route and shared-state tests."""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .facts import Journal, Insufficient, as_unit
from .test_schema import toy
from .run import run
from .robustness import shared_endpoints, reduction
from .profiles import group_nodes
from .dependencies import tight_bounds, shared_parameter_tests
from .meaning import semantic_hints


class TestFlow(unittest.TestCase):
    def test_program(self):
        p,methods=toy()
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            work=root/"in"
            work.mkdir()
            p["numeric"]["reference"]=p["numeric"]["views"][0]
            p["model"]["reference"]=p["numeric"]["views"][0]["port"]
            p["modelHash"]="ref"
            (work/"pre.json").write_text(json.dumps(p),encoding="utf8")
            h=hashlib.sha256((work/"pre.json").read_bytes()).hexdigest()
            r=dict(modelHash="ref",preparedArtifactSha256=h,completeLciaScores=True,x=[1,.75],g=[1.875],h=[7.5])
            (work/"cal.json").write_text(json.dumps(r),encoding="utf8")
            (work/"f.json").write_text(json.dumps(methods),encoding="utf8")
            (work/"roster.csv").write_bytes(b"prod,run,rel,result\npot,central,.,7.5\n")
            cfg=dict(schema="lcl-map/1",method="f@1",factors="f.json",
                     index=dict(path="roster.csv",fields=dict(subject="prod",scenario="run",path="rel",reported="result"),
                                ports=dict(prepared="pre.json",result="cal.json")))
            spec=root/"schema.json"
            spec.write_text(json.dumps(cfg),encoding="utf8")
            one=run(work,spec,root/"one")
            two=run(work,spec,root/"two")
            self.assertEqual(one["counts"],{"unknown":1})
            self.assertEqual(one["files"],two["files"])
            self.assertEqual(one["coverage"]["factor_cells_checked"],1)
            self.assertRaises(Insufficient,run,work,spec,work/"unsafe")
            self.assertRaises(Insufficient,run,work,spec,root/"two")
            r["h"]=[8.]
            (work/"cal.json").write_text(json.dumps(r),encoding="utf8")
            bad=run(work,spec,root/"bad")
            self.assertEqual(bad["counts"]["proven_error"],2)

    def test_same_value_different_physical_graph(self):
        p,cf=toy()
        n=p["numeric"]
        a,_,_=group_nodes(n,0)
        n["a"][1][0]/=2
        n["b"][0][1]*=2
        b,_,_=group_nodes(n,0)
        self.assertNotEqual(a,b)

    def test_joint_endpoints(self):
        data={"p":{"A":(0,"r1"),"B":(1,"r2")},"q":{"A":(1,"r3"),"B":(0,"r4")}}
        t=shared_endpoints(data)
        self.assertFalse(t["lower"]["feasible"])
        self.assertEqual(len(t["upper"]["irreducible_witness"]),2)
        del data["p"]["A"]
        self.assertIsNone(shared_endpoints(data))
        p=reduction([dict(knob=k,delta=v,ref=str(i))for i,(k,v) in enumerate([("x",-4),("x",1),("z",3),("w",0)])])
        self.assertEqual(p["envelope_width"],7)
        self.assertEqual(p["remove"]["x"]["shrinkage"],4)
        self.assertEqual(as_unit(5,"1","1"),5)
        self.assertRaises(Insufficient,as_unit,1,"piece","1")

    def test_shared_intensity_and_wrong_transfer(self):
        m=[dict(activity=.5,prior=1.,value=1.5,original=2),dict(activity=.8,prior=2.,value=2.8,original=2)]
        lo,hi=tight_bounds(m)
        self.assertTrue(lo<3<hi)
        m[-1]["value"]=2.9
        lo,hi=tight_bounds(m)
        self.assertGreater(lo,hi)
        j=Journal()
        j.proofs["sensitivity"]={"observations":{k:[dict(setting='{"energy":3}',value=v,ref="r"+k)]
                                                  for k,v in (("s",1.5),("t",2.8))}}
        p=[dict(subject=k,derivative=q,prior=v,refs=["x"])for k,q,v in (("s",.5,1.),("t",.8,2.))]
        j.proofs["transfer"]=[dict(change=[2.,3.],driver="current",unit="kWh",predictions=p,
                                   observed_cases=["u","v"],observed_refs=["u","v"])]
        c={"u":dict(ref="u"),"v":dict(ref="v",parameters='{"energy":3}')}
        shared_parameter_tests(j,c)
        self.assertFalse(j.findings)
        self.assertEqual(j.metrics["joint_parameter_systems"],1)
        self.assertEqual(j.metrics["joint_parameter_ablation"],2)
        j.proofs["sensitivity"]["observations"]["t"][0]["value"]=2.9
        shared_parameter_tests(j,c)
        self.assertIn("SCALAR_INFERENCE",{x["code"] for x in j.findings})

    def test_semantics_no_name_to_technology(self):
        cfg=[dict(meaning="sintering",kind="process",mentions=["烧结"],tokens=["sintering"])]
        item={"p":dict(variant="有条件，可能使用烧结",ref="orig")}
        meta={"p":dict(notes="资料未知，未证烧结方式",ref="sc")}
        node={("p","a"):[dict(label="p sintering",key="out",ref="pr",activity=1)]}
        sample={"k":dict(subject="p",scenario="a")}
        j=Journal()
        semantic_hints(j,cfg,item,meta,node,sample)
        self.assertFalse(j.findings)
        meta["p"]["notes"]="按原文采用烧结工艺"
        semantic_hints(j,cfg,item,meta,node,sample)
        self.assertEqual(j.findings[0]["status"],"review")
        node["p","a"].append(dict(label="sintering",key="step",ref="pr#2",activity=5))
        j=Journal()
        semantic_hints(j,cfg,item,meta,node,sample)
        self.assertFalse(j.findings)


if __name__=="__main__":
    unittest.main()
