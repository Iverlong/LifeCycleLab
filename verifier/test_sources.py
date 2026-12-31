import hashlib
from pathlib import Path
import tempfile
import unittest

from .citations import direct_factor_quotes,exclusive_forms,citations
from .facts import Source,Insufficient,unit


class TestEvidence(unittest.TestCase):
    def test_limited_scope_vs_mentions(self):
        self.assertEqual(exclusive_forms("示例有罐装、瓶装。"),set())
        self.assertEqual(exclusive_forms("仅适用于纸盒。"),{"carton"})
        self.assertFalse(exclusive_forms("混合与干燥，支持多种工艺。"))
        self.assertEqual(exclusive_forms("only valid for bottles and cans."),{"bottle","can"})

    def test_direct_co2(self):
        self.assertEqual(list(direct_factor_quotes("估计 0.12 t CO₂/GJ。"))[0][:2],(120.,"GJ"))
        for raw in ("0.12 t CO2e/GJ","0.18 kg CO2 eq/t","11–17 kg CO2/kg","⅓ kg CO2/kW"):
            self.assertFalse(list(direct_factor_quotes(raw)))

    def test_ambiguous_source(self):
        refs=list(citations("r1+r2 (prototype)+r3",{"r1":{},"r2":{}},r"[+]"))
        self.assertEqual(refs,[("r1",None),("r2","prototype"),("r3",None)])
        self.assertRaises(Insufficient,unit,"MG")

    def test_receipt_is_binary_hash_only(self):
        with tempfile.TemporaryDirectory() as temp:
            src=Source(temp)
            doc=Path(temp)/"record.pdf"
            doc.write_bytes(b"synthetic example")
            self.assertEqual(src.pin_document("record.pdf"),hashlib.sha256(doc.read_bytes()).hexdigest())
            self.assertRaises(Insufficient,src.read,"record.pdf")
            doc.write_bytes(b"altered")
            self.assertRaises(Insufficient,src.verify)


if __name__=="__main__":
    unittest.main()
