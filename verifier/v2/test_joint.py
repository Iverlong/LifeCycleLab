from __future__ import annotations
from unittest import TestCase
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import numpy as np
from ..facts import Insufficient,sha256,Journal
from ..test_schema import toy
from .hybrid import stable_solve,combine
from .screen import matched_pair
from .stages import crossing,identifying_patterns
from .run import run


def sheet(rate,upstream,extra=0.,key="raw",output=1.):
    a=np.array([[0.,0.],[rate,0.]])
    b=np.array([[5.+extra,upstream]])
    y=np.array([output,0.])
    cf=np.array([1.])
    stages=["finishing","supplies"]
    return dict(a=a,b=b,cf=cf,y=y,stages=stages,key=key,ref=key,
                signature=([("factory","finishing","unit"),(key,"supplies","kg")],["gas"]),
                solution=stable_solve(a,b,cf,y,stages),refs=["a","b"])


def tests(a,b,c=None):
    rows=[dict(setting='{"weather":"season"}',value=a,ref="x"),
          dict(setting='{"loss":0.1}',value=b,ref="y")]
    if c is not None:rows.append(dict(setting='{"loss":0.1,"weather":"season"}',value=c,ref="z"))
    return rows


class JointTests(TestCase):
    def test_combine_exact_interaction(self):
        pair=combine(sheet(1.,3.),sheet(1.5,3.),sheet(1.,4.))
        self.assertTrue(pair["only_joint"])
        self.assertAlmostEqual(pair["total"]["total"],11.)
        self.assertAlmostEqual(pair["interaction"],.5)
        self.assertAlmostEqual(pair["total"]["activity"][1],1.5)
        self.assertEqual(len(pair["changes"]),2)

    def test_rename_and_swap(self):
        for key in ["fibre","ore","part.8","质检膜"]:
            for a,b in [(1.5,4.),(1.75,4.2)]:
                one=sheet(1.,3.,key=key)
                two=sheet(a,3.,key=key)
                three=sheet(1.,b,key=key)
                self.assertEqual(combine(one,two,three)["total"],combine(one,three,two)["total"])

    def test_random_pairs(self):
        rand=np.random.default_rng(1168)
        for q,p,d,e in rand.uniform(.1,10.,(120,4)):
            one=combine(sheet(q,p),sheet(d,p),sheet(q,e))
            self.assertAlmostEqual(one["total"]["total"],5+d*e,places=9)
            self.assertAlmostEqual(one["interaction"],(d-q)*(e-p),places=9)

    def test_incompatible(self):
        base=sheet(1.,3.)
        left=sheet(1.,4.)
        for right in [sheet(1.,6.),sheet(2.,3.,key="other"),sheet(1.5,3.,output=2.),sheet(1.,3.)]:
            self.assertRaises(Insufficient,combine,base,left,right)
        a=np.array([[0.,1.],[2.,0.]])
        self.assertRaises(Insufficient,stable_solve,a,left["b"],left["cf"],left["y"],left["stages"])

    def test_cycle(self):
        a=np.array([[0.,.3],[1.,0.]])
        sol=stable_solve(a,np.eye(2),np.array([.5,.4]),np.array([1,0]),["steel","coke"])
        self.assertAlmostEqual(sol["total"],.9/.7)

    def test_only_both_reverse(self):
        result=matched_pair("a","b",10,7,tests(8,8),tests(7,7))
        self.assertEqual(result["opposed"][0]["interaction_to_tie"],1)
        self.assertIsNone(result["opposed"][0]["observed"])
        self.assertFalse(matched_pair("b","a",9,4,tests(1,1),tests(4,4))["opposed"])
        self.assertFalse(matched_pair("b","a",9,9,tests(12,12),tests(14,14))["opposed"])

    def test_actual_overrules_screen(self):
        result=matched_pair("a","b",10,7,tests(8,8,7.5),tests(7,7,7))
        self.assertFalse(result["opposed"])
        self.assertEqual(result["conflicts"],1)
        result=matched_pair("a","b",10,7,tests(8,8,6),tests(7,7,7))
        self.assertEqual(result["opposed"][0]["observed"],-1)
        self.assertFalse(matched_pair("a","b",10,7,tests(8,8,6),tests(7,7))["opposed"])

    def test_repeated_settings_are_not_selected(self):
        result=matched_pair("a","b",10,7,tests(8,8)*2,tests(7,7))
        self.assertFalse(result["opposed"])
        self.assertEqual(result["combinations"],0)

    def test_cross_stage_inference(self):
        g={"u":11.,"m":19.,"v":17.}
        s={p:-.11*q for p,q in g.items()}
        exposure={("finishing","post","kWh"):g}
        self.assertEqual(identifying_patterns(s,exposure)[0]["stage"],"finishing")
        scale={k:q*1000 for k,q in g.items()}
        both={**exposure,("raw","ingot","g"):scale}
        self.assertEqual(len({t["stage"]for t in identifying_patterns(s,both)}),2)
        shift={**s,"m":0}
        self.assertEqual(identifying_patterns(shift,both),[])

    def test_single_changes_and_joint(self):
        base={"paint":7,"spinning":4,"mix":2}
        terms=[dict(knob="u",delta=-2.,stage="paint"),dict(knob="v",delta=2.,stage="spinning")]
        n,hits=crossing(base,terms)
        self.assertEqual(n,1)
        self.assertEqual(hits[0]["margin"],1)
        self.assertTrue(hits[0]["only_joint"])
        self.assertEqual(crossing(base,[terms[0],{**terms[1],"knob":"u"}]),(0,[]))
        self.assertEqual(crossing(base,[terms[0],{**terms[1],"delta":1.}]),(1,[]))

    def test_full_adapter_replay_and_unknown(self):
        p,cf=toy()
        with TemporaryDirectory()as d:
            base=Path(d)
            root=base/"ceramic"
            root.mkdir()
            p["numeric"]["reference"]=p["numeric"]["views"][0]
            p["model"]["reference"]=p["numeric"]["views"][0]["port"]
            p["modelHash"]="ref"
            (root/"physical.json").write_text(json.dumps(p),encoding="utf-8")
            result=dict(modelHash="ref",preparedArtifactSha256=sha256((root/"physical.json").read_bytes()),
                        completeLciaScores=True,x=[1,.75],g=[1.875],h=[7.5])
            (root/"q.json").write_text(json.dumps(result),encoding="utf-8")
            (root/"cf.json").write_text(json.dumps(cf),encoding="utf-8")
            (root/"info.tsv").write_bytes(b"part\troute\tplace\tvalue\ncup\ta\t.\t7.50\n")
            cfg=dict(schema="lcl-map/1",method="f@1",factors="cf.json",
                index=dict(path="info.tsv",fields=dict(subject="part",scenario="route",path="place",reported="value"),
                ports=dict(prepared="physical.json",result="q.json")))
            path=base/"rules.json"
            path.write_text(json.dumps(cfg),encoding="utf8")
            one=run(root,path,base/"one")
            two=run(root,path,base/"two")
            self.assertEqual(one["files"],two["files"])
            self.assertEqual(one["counts"],{"unknown":1})
            self.assertRaises(Insufficient,run,root,path,base/"two")
            self.assertRaises(Insufficient,run,root,path,root/"bad")
            result["h"]=[9.4]
            (root/"q.json").write_text(json.dumps(result),encoding="utf-8")
            bad=run(root,path,base/"bad")
            self.assertEqual(bad["counts"]["proven_error"],2)
            self.assertEqual(bad["model_calls"],0)
