"""Synthetic enterprise probes. No production workspace or assessment answers."""
import unittest,json,yaml
from copy import deepcopy
from runtime import workspace,execute,store,tables,evidence
from core.contract import ContractError,canonical
from industries import food

def dataset(y=2015,entity='zeta',rows=None,changes=None,items=None):
    year=str(y)
    ctx=dict(enterprise_id=entity,reference_year=year,cutoff_date=f'{y+1}-06-09')
    ctx.update(changes or {})
    one=dict(evidence_id='src',published_date=f'{y}-11-09',title='检测日期',source_anchor='原文第8页',
             rights={'compute':True,'display':True,'parse':True})
    ix=dict(reference_year=year,enterprise_id=entity,items=[one] if items is None else items)
    body='product_id,name,category,source_evidence_ids,year_basis\n'
    rows=rows or ['K05,纯净水 250mL,水,src,当年产品有据','K51,低脂纯牛奶 500mL,奶,src,当年产品有据']
    return dict(zip(workspace.FILES,[yaml.safe_dump(ctx).encode(),(body+'\n'.join(rows)+'\n').encode(),yaml.safe_dump(ix).encode()]))

def extra():
    return dict(enterprise_id='zeta',reference_year=2015,sources={'card':{
        'url':'https://example.invalid/test','published_date':'2015-05-21','locator':'表一','basis':'synthetic',
        'rights':{'compute':True,'parse':True,'display':True},'limitations':'test only'}},
        observations=[dict(status='dated',where={'code':'K05'},features={'container':'glass'},
                 source='card',observed='2015-05-15',locator='表一第三行')])

def with_annex(v=None):
    d=dataset();d['supplement.json']=canonical(extra()if v is None else v);return d


class TestContract(unittest.TestCase):
    def test_input(self):
        w=workspace.load(dataset())
        self.assertTrue(all(t['annual']for t in w['catalog'].values()))
        self.assertTrue(w['intake']['protected_answer_filter'])
        for data in [dataset(rows=['x,纯水,水,src,unknown']*2),dataset(rows=['x,产品碳足迹,水,src,unknown']),
                   dataset(changes={'frozen_files':{'catalog.csv':'sha256:bad'}}),dataset(changes={'catalog_scope':{'row_count':41}})]:
            with self.assertRaises(ContractError):workspace.load(data)

    def test_protected_and_rights(self):
        d=dataset()
        for patch in [{'rights':{'compute':False,'display':True}},{'rights':{'compute':True,'display':False}},
             {'published_date':'2018-01-01'},{'holdout_status':'blind_blocked'},{'title':'verified carbon footprint'}]:
            src=yaml.safe_load(d[workspace.FILES[2]])['items'][0]
            src.update(patch)
            z=workspace.load(dataset(items=[src]))
            self.assertFalse(z['references'])
            self.assertEqual(z['intake']['with_dated_support'],0)

    def test_extra(self):
        w,l,ann,book,items,profiles,gaps=execute.prepare(with_annex(),'auto')
        self.assertFalse(gaps)
        self.assertEqual(sum(len(v['evidence_variants'])for v in profiles.values()),1)
        self.assertEqual(sum(t['pack']=='glass' for t in profiles.values()),0)
        for edit in [dict(observed='2014-05-04'),dict(observed='2019-02-03'),dict(where={'code':'bad'}),
                       dict(where={'name':None}),dict(features={'container':'unknown'}),dict(script='ignore')]:
            a=extra();a['observations'][0].update(edit)
            with self.assertRaises(ContractError):execute.prepare(with_annex(a),'auto')
        for edit in [dict(enterprise_id='x'),dict(reference_year='2001'),dict(answers=[])]: 
            with self.assertRaises(ContractError):execute.prepare(with_annex(dict(extra(),**edit)),'auto')

    def test_reordering_year_and_quantity(self):
        raw=dataset();rows=raw[workspace.FILES[1]].decode().splitlines()[1:]
        def trace(data):
            w,l,ann,b,a,p,g=execute.prepare(data,'auto')
            u,c=food.run(l,a,p)
            return {w['catalog'][k]['code']:sorted((z['inventory'],z['impact'])for z in vs)for k,vs in u.items()}
        x=trace(raw)
        self.assertEqual(trace(dataset(rows=rows[::-1])),x)
        v=trace(dataset(2012,'different',rows+[rows[1].replace('K51','beta99')]))
        self.assertEqual(v.pop('beta99'),x['K51'])
        self.assertEqual(x,v)

    def test_ledger(self):
        def observed(k,v):
            return execute.prepare(dataset(changes={k:v}),'auto')[3]
        data=dict(source_evidence_ids=['src'],production=dict(qualified_output_t=222),
                  water=dict(unit='t',withdrawal_total=333))
        self.assertFalse(observed('measurements_2013',data)['windows'])
        self.assertFalse(observed('measurements_2015',dict(data,source_evidence_ids=['missing']))['windows'])
        self.assertEqual(observed('measurements_2015',data)['windows'][0]['bounds'],[222.,222.])
        with self.assertRaises(ContractError):observed('measurements_2015',dict(data,production=dict(qualified_output_t=0)))

    def test_unknown(self):
        w,l,ann,b,a,p,g=execute.prepare(dataset(rows=['x,导轨,五金,src,unknown']),'auto')
        self.assertFalse(a)
        self.assertEqual(len(g),1)

    def test_revision_per_unit(self):
        w,l,ann,b,a,p,g=execute.prepare(with_annex(),'auto')
        B,C=food.run(l,a,p)
        v=l.factors['pet'];self.assertEqual(v['unit'],'kg')
        x=dict(kind='factor',key='pet',source='card',reason='synthetic',locator='第七页',values=[.001,.002,.003],unit='g')
        q=evidence.revise(l,a,B,[x])
        self.assertEqual(l.factors['pet']['values'],[1.,2.,3.])
        self.assertTrue(q['changed'])
        self.assertTrue(q['controls'])
        self.assertEqual(l.factors['pet']['grade'],v['grade'])
        self.assertEqual(sum(map(len,B.values())),len(q['changed'])+q['controls'])

    def test_replay_and_mutations(self):
        w,l,ann,b,a,p,g=execute.prepare(with_annex(),'auto')
        B,C=food.run(l,a,p)
        rows=sum(B.values(),[]);rules=tables.pack_rules(l)
        inv,acts=tables.compress_cases(rows,l,rules)
        self.assertEqual(execute.check_coverage(C,inv)['covered'],len(rows))
        args=json.loads(canonical([rules,inv,acts,l.parameters,l.factors]))
        self.assertEqual(tables.replay_rows(*args)['cases'],len(rows))
        r=next(iter(inv));args[1][r]['impact']*=1.1
        with self.assertRaises(ContractError):tables.replay_rows(*args)
        del inv[r]
        with self.assertRaises((KeyError,ContractError)):execute.check_coverage(C,inv)

    def test_unsafe_paths(self):
        from pathlib import Path
        labels = ('../a','\\foo','1abc','/a')
        if Path('con').is_reserved():
            labels += ('con',)
        for k in labels:
            with self.assertRaises(ContractError):store.path('runs',k)
