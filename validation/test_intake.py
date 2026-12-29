"""Schema variation and quarantine controls for food workspaces."""
import unittest,yaml,json
from validation.test_io import dataset
from runtime import execute,workspace
from core.contract import ContractError
from industries import food


def contract(lines):
    raw=dataset()
    H,C,E=workspace.FILES
    head=yaml.safe_load(raw[H]);head.pop('reference_year')
    head.update(catalog={'rows':len(lines)})
    raw[H]=yaml.safe_dump(head).encode()
    raw[C]=('\n'.join(['product_id,name,category,reference_year,source_evidence_ids,record_level,net_amount,net_unit,year_basis,sub_category']+lines)+'\n').encode()
    return raw

A='x,轻鲜牛奶,乳品,2015,src,规格,250,mL,2015年有据,鲜奶'
B='y,原味酸奶,乳品,2015,src,系列,200,g,2015年有据,低温酸奶'

class IntakeVariations(unittest.TestCase):
    def test_consensus(self):
        a=execute.prepare(contract([A,B]),'auto')
        w,l,ann,b,items,profiles,gaps=a
        self.assertEqual(w['intake']['year'],'2015')
        self.assertEqual(len(items),2)
        self.assertEqual(w['intake']['with_dated_support'],1)
        self.assertEqual(w['intake']['scope_evidence_only'],1)
        self.assertEqual({(v['route'],v['amount'],v['unit'])for v in profiles.values()},
              {('pasteurized',.25,'L'),('fermented',.2,'kg')})
        for year in ['2014','','1998']:
            with self.assertRaises(ContractError):workspace.load(contract([A,B.replace('2015,',year+',')]))
    def test_quarantine(self):
        m=contract([A,B.replace('src','src|PCF-DEMO')])
        w,l,ann,b,items,profiles,gaps=execute.prepare(m,'auto')
        self.assertEqual(len(items),1);self.assertEqual(len(gaps),1)
        q=w['catalog'][next(iter(gaps))]
        self.assertIn('隔离',q['hold'])
        self.assertFalse(q['annual'])
        self.assertFalse(q['fields'])
        self.assertFalse(q['direct'])
        self.assertNotIn('PCF-DEMO',str(q))
        self.assertNotIn('原味酸奶',str(q))
    def test_hidden_restricted_reference(self):
        m=contract([A,B.replace('src','source-b')])
        idx=workspace.FILES[2]
        ref=yaml.safe_load(m[idx])
        ref['items'].append(dict(ref['items'][0],evidence_id='source-b',title='Environmental declaration EPD'))
        m[idx]=yaml.safe_dump(ref).encode()
        w=workspace.load(m)
        self.assertEqual(w['intake']['quarantined_rows'],1)
    def test_missing_explicit_authorization(self):
        w,l,ann,b,items,profiles,gaps=execute.prepare(contract([A.replace('src','unknown'),B]),'auto')
        self.assertEqual(len(items),1);self.assertEqual(len(gaps),1)
        self.assertFalse(any(t['annual']for t in w['catalog'].values()))

