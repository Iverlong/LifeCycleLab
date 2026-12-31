from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json
from ..facts import Source, Journal, sha256
from .alignment import scan, align
from .paper import eligible, physical_pages, pull
from .inventory import trace
from .priorities import prioritize


class PaperTests(TestCase):
    def test_scoped_pages(self):
        self.assertEqual(physical_pages("据PDF第 2 页、第7页；正文第101页"),[2])
        self.assertEqual(physical_pages("依据PDF第3-5、7页，年报第202页"),[3,4,5,7])
        self.assertEqual(physical_pages("PDF p. 11; 见表 33"),[11])
        self.assertEqual(physical_pages("第8-12页，PDF 1-300页，图5"),[])
        self.assertEqual(physical_pages("PDF 2页第1行，7页第3行"),[2,7])

    def test_extraction_permissions(self):
        with TemporaryDirectory()as d:
            root=Path(d)
            p=root/"docs"/"audit.pdf"
            p.parent.mkdir()
            p.write_bytes(b"synthetic object")
            src=Source(root)
            rec=dict(id="s",local="docs/audit.pdf",url="https://example.invalid/s",
                     sha=sha256(p.read_bytes()),locator="PDF第3页")
            pcy=dict(folders=["docs"],local_public_only=True,require_physical_pages=True)
            self.assertIsNone(eligible(src,rec,pcy))
            self.assertTrue(eligible(src,rec,{}))
            for field,value in [("url","file:///etc"),("access","private"),("sha","ff"),
                                ("local","../m/audit.pdf"),("access","仅允许摘要"),("local","docs/absent.pdf")]:
                self.assertTrue(eligible(src,{**rec,field:value},pcy))
            fields={k:k for k in rec}
            cfg=dict(receipts=dict(path="data.json",fields=fields),document_policy=pcy)
            (root/"data.json").write_text(json.dumps([rec]),encoding="utf-8")
            self.assertEqual(list(pull(src,cfg,lambda *_:""))[0][0]["status"],"unreadable")

    def test_energy_context(self):
        text="塔式炉试验\n能源用途          单位kWh\n预热耗电 122 kWh\n后续冷却耗电 18 kWh\n电费金额 1820 元"
        one=scan(text,"预热耗电122 kWh")
        self.assertEqual(len(one),1)
        self.assertEqual(one[0][1]["further"],[18.0])
        self.assertEqual(one[0][1]["line"],4)
        self.assertFalse(scan(text,"预热耗电122 kWh，冷却另用18 kWh"))
        self.assertFalse(scan(text,"总量 122 美元"))
        self.assertFalse(scan("配件成本 900 元\n外购附件 12000 元","配件成本 900 元"))

    def test_domain_and_id_neutral(self):
        for phrase,near in [("涂层面积 76 m2","工序二次涂层 21 m2"),
                            ("waste sludge 76 kg","additional waste 21 kg"),
                            ("蒸汽供热 76 GJ","后续供热 21 GJ"),
                            ("input 76 kg","additional feed 21 kg")]:
            for identifier in ("OEM-L","H001","β"):
                text=identifier+" "+phrase+"\n"+near
                self.assertEqual(scan(text,phrase)[0][1]["further"],[21.0])
        self.assertFalse(scan("成品投入 47 kg\n"+"不相关内容\n"*7+"另加原料 5 kg","成品投入 47 kg"))

    def test_unknown_labels_in_physical_table(self):
        for label in ["Nyx","石片","纺线","板芯"]:
            text="Input    kg\n"+label+"          265.4\nRil         132.4"
            r=scan(text,label+" 265.4 kg")
            self.assertEqual(len(r),1)
            self.assertIn("numeric_column",r[0][1]["signals"])
        self.assertFalse(scan("Input    kg\nNyx         265.4\nRil           132.4 L","Nyx 265.4 kg"))
        self.assertFalse(scan("成本    金额\nNyx         265.4\nRil           132.4","Nyx 265.4 kg"))

    def test_receipt_to_process(self):
        with TemporaryDirectory() as d:
            p=Path(d)
            (p/"att").mkdir()
            (p/"att/p.pdf").write_bytes(b"unit test")
            rec=dict(id="x",local="att/p.pdf",url="https://example.invalid/q",
                     sha=sha256(b"unit test"),locator="PDF第1页")
            j=Journal()
            j.proofs["evidence_bindings"]=dict(source_uses={"x":[dict(subject="m",scenario="ref",
                 process="task",location="trace.csv#line=2")]})
            mapping={}
            for key,record in [("receipts",rec),("ledger",dict(id="x",observation="熔化耗电 11 kWh"))]:
                (p/(key+".json")).write_text(json.dumps([record]),encoding="utf8")
                mapping[key]={"path":key+".json","fields":{k:k for k in record}}
            cfg={**mapping,"base":"ref","document_policy":dict(folders=["att"],local_public_only=True,require_physical_pages=True)}
            from .paper import pull as raw_pull
            with patch("verifier.v2.alignment.pull",lambda s,c:raw_pull(s,c,lambda *_:"熔化耗电 11 kWh\n后续耗电 28 kWh")):
                align(j,Source(p),cfg)
            self.assertEqual(len(j.findings),1)
            finding=j.findings[0]
            self.assertEqual(finding["status"],"review")
            self.assertIn("att/p.pdf#page=1&line=2",finding["references"])
            self.assertEqual(finding["subjects"],["m"])
            cards,_=prioritize(j.findings)
            sample=cards[0]["evidence"]["candidates"][0]
            self.assertEqual(cards[0]["evidence"]["source_table"],sample["ledger"])
            self.assertEqual(cards[0]["evidence"]["registration"],sample["register"])
            self.assertNotIn("后续耗电",json.dumps(finding,ensure_ascii=False))


class PathTests(TestCase):
    def test_quantity_trace(self):
        process={"p":dict(id="r",version="v",unit="kg",activity=.2,ref="row")}
        values={("r","v"):dict(activity=.2,intensity=1)}
        self.assertEqual(trace(200,"g","p",process,values)[0],"active")
        self.assertEqual(trace(.2,"L","p",process,values)[0],"unknown_path")
        self.assertEqual(trace(200,"g","p",{},values)[0],"no_process")
        self.assertEqual(trace(200,"g",None,process,values)[0],"no_binding")
        self.assertEqual(trace(200,"kg","p",process,values)[0],"different_activity")
        values["r","v"]["intensity"]=0
        self.assertEqual(trace(200,"g","p",process,values)[0],"zero_net")

    def test_hard_errors_cannot_be_truncated(self):
        j=Journal()
        for x in range(10):
            j.finding("ERR","proven_error",[str(x)],["x"],"x","y")
        j.finding("OTHER","unknown",["z"],["r"],"x","y")
        items,idx=prioritize(j.findings,3)
        self.assertEqual(len(items),10)
        self.assertEqual(len(idx),11)
        self.assertTrue(all(x["status"]=="proven_error"for x in items))

    def test_duplicates_and_visibility(self):
        j=Journal()
        for k in ("refX","refY"):
            j.finding("SOURCE_MATERIAL","review",["part"],[k],"x","y",
                      details=dict(role="fibre",key=k,examples=[dict(s=k)]))
        for k in ("unrelated","another","other"):
            j.finding(k,"unknown",[],[k],"w","u")
        items,index=prioritize(j.findings,2)
        self.assertEqual(len(items),2)
        self.assertEqual(items[0]["merged"],2)
        self.assertEqual(set(items[0]["references"]),{"refX","refY"})
        self.assertEqual({x for t in index for x in t["contributors"]},{r["id"]for r in j.findings})
        self.assertEqual(prioritize(j.findings[::-1],2),(items,index))
