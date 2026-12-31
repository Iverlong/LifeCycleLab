from __future__ import annotations
from unittest import TestCase
from pathlib import Path
import tempfile
import json
import shutil
from ..facts import Journal,Source
from .paper import read_page
from .inventory import check_inventory
from .alignment import scan
from .priorities import prioritize
from .stages import run as stages
from .screen import run as paired


def document():
    s=b"BT /F1 14 Tf 40 400 Td (load 21 kWh) Tj 0 -30 Td (additional 13 kWh) Tj ET"
    raw=b"%PDF-1.4\n"
    offsets=[]
    for i,body in enumerate([b"<< /Type /Catalog /Pages 2 0 R >>",
          b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
          b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 450 600] /Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
          b"<< /Length "+str(len(s)).encode()+b" >>\nstream\n"+s+b"\nendstream",
          b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"],1):
        offsets.append(len(raw))
        raw+=f"{i} 0 obj\n".encode()+body+b"\nendobj\n"
    xref=len(raw)
    raw+=b"xref\n0 6\n0000000000 65535 f \n"+b"".join(f"{o:010d} 00000 n \n".encode()for o in offsets)
    return raw+b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n"+str(xref).encode()+b"\n%%EOF"


def sample(directory,unit="kg"):
    j=Journal()
    j.proofs={"cases":{},"native":{},"graph_identity":{},"sensitivity":{"observations":{}}}
    manifest=[]
    rows=[]
    for idx,part in enumerate(["wire","shroud","hub","plate"]):
        q=idx+1
        r=idx+2
        amount=7*q+4*r
        j.proofs["cases"][part]=dict(scenario="X",subject=part,ref="index",prepared="calc",
             key=part,value=amount,basis="lot",impact_unit="Q")
        j.proofs["graph_identity"][part]=str(q)
        j.proofs["sensitivity"]["observations"][part]=[
             dict(ref="r",knob="p",setting='{"p":7}',delta=-2*q,value=amount-2*q),
             dict(ref="s",knob="k",setting='{"k":5}',delta=1.5*r,value=amount+1.5*r)]
        manifest.append(dict(subject=part,scenario="X",primary=q,coating=r,adhesive=0.3))
        nodes=[]
        for stage,label,n,b in [("body","substrate",q,7.),("surface","coating",r,4.)]:
            rows.append(dict(subject=part,scenario="X",key=label,stage=stage,id=label,version="1",unit=unit,activity=n))
            nodes.append(dict(process=[label,"1"],unit=unit,activity=n,intensity=b,contributions=n*b))
        j.proofs["native"][part]={"from_sources":{"nodes":nodes}}
    cfg={"base":"X","sensitivity":{"path":"dummy"},"balance":[dict(components=["adhesive"],unit="kg")],
         "bindings":[("primary","kg","substrate"),("coating","kg","coating")]}
    for key,items in [("inventory",manifest),("processes",rows)]:
        path=key+".json"
        (directory/path).write_text(json.dumps(items),encoding="utf-8")
        cfg[key]={"path":path,"fields":{k:k for k in items[0]}}
    return j,cfg


class Boundaries(TestCase):
    def test_in_memory_pdf(self):
        tool=shutil.which("pdftotext")
        if not tool:self.skipTest("text layer utility missing")
        doc=read_page(document(),tool,1)
        self.assertIn("21",doc)
        self.assertIn("13",doc)
        self.assertEqual(len(scan(doc,"load 21 kWh")),1)
        self.assertEqual(read_page(document(),tool,2),"")

    def test_missing_component(self):
        with tempfile.TemporaryDirectory() as d:
            j,cfg=sample(Path(d))
            check_inventory(j,Source(d),cfg)
            self.assertEqual(len(j.findings),1)
            self.assertEqual(j.findings[0]["evidence"]["field"],"adhesive")
            self.assertEqual(j.findings[0]["status"],"unknown")
            self.assertEqual(j.metrics["positive_input_paths"],12)
            self.assertEqual(j.metrics["base_fields_requiring_alignment"],4)
            self.assertEqual(len(prioritize(j.findings)[0]),1)

    def test_activity_fit_and_negative_control(self):
        with tempfile.TemporaryDirectory() as d:
            j,cfg=sample(Path(d))
            stages(j,Source(d),cfg)
            self.assertEqual(j.metrics["localized_one_factor_changes"],8)
            self.assertEqual(j.metrics["joint_stage_tests"],4)
            # All references same latent graph: reject cross-item assignment.
            j,cfg=sample(Path(d))
            j.proofs["graph_identity"]={k:"duplicated"for k in j.proofs["cases"]}
            stages(j,Source(d),cfg)
            self.assertEqual(j.metrics["localized_one_factor_changes"],0)

    def test_cross_units_do_not_pair(self):
        with tempfile.TemporaryDirectory() as d:
            j,cfg=sample(Path(d))
            j.proofs["ambit"]={"comparison_criteria":{k:["q","count"]for k in j.proofs["cases"]}}
            for n,(k,x)in enumerate(j.proofs["cases"].items()):
                x.update(method="s",demand=1.,impact_unit="unit-"+str(n))
            paired(j,cfg)
            self.assertEqual(j.metrics["paired_subjects_tested"],0)
            for x in j.proofs["cases"].values():x.update(impact_unit="same")
            paired(j,cfg)
            self.assertEqual(j.metrics["paired_subjects_tested"],6)
