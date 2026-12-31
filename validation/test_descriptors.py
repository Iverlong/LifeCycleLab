"""Generic set logic plus the field-level food adapter."""
from pathlib import Path
import sys,unittest,itertools,copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.subset_stability import universe,frontier,row_frontiers
from extensions.food_evidence import dimensions,clean_row,compare,DIM
from extensions.catalog_guard import retention,analyze_one,save
from industries import profile
from core import contract

class CubeTests(unittest.TestCase):
    def test_every_three_input_function(self):
        subsets=universe(('a','b','c'))
        s=[set(x) for x in subsets]
        for change in itertools.product((False,True),repeat=7):
            a=(False,*change)
            bad=[t for t,v in zip(s,a) if v]
            good=[t for t in s if all(t & fail for fail in bad)]
            x=frontier(a)
            self.assertEqual([s[i] for i in x['cuts']],[t for t in bad if not any(u<t for u in bad)])
            self.assertEqual([s[i] for i in x['retain']],[t for t in good if not any(u<t for u in good)])
            self.assertEqual([s[i] for i in x['restorations']],[t for t in s if t not in bad and any(u<t for u in bad)])
            self.assertEqual([s[i] for i in x['mandatory']],[t for t in bad if len(t)==1])
    def test_cancellation(self):
        r=frontier([False,True,False,False])
        self.assertEqual(r['restorations'],[3])
        self.assertEqual(r['retain'],[1]) # Empty description looked safe. Removing a alone did not.
    def test_interaction(self):
        r=row_frontiers([[],[],[],['dimension']],['dimension','other'])
        self.assertEqual(r['any']['cuts'],[3])
        self.assertEqual(r['any']['retain'],[1,2])
        self.assertEqual(r['other']['retain'],[0])
        self.assertEqual(frontier([False]),r['other'])
    def test_invalid(self):
        for bad in ([],[False]*3,[1,0],[False,None],[True]):
            with self.assertRaises(ValueError):frontier(bad)
        for bad in (('a','a'),(' a',),('',),tuple(str(i)for i in range(17))):
            with self.assertRaises(ValueError):universe(bad)
        with self.assertRaises(ValueError):row_frontiers([[],['x']],['y'])

class MaskTests(unittest.TestCase):
    def row(self):
        return dict(name='x',group='A',hold=None,fields=dict(category='A',sub_category='B',
           subcategory='B',product_type='C',net_amount='10',net_content_value='10',
           net_content_unit='g',net_unit='g',packaging='纸盒',source_evidence_id='keep'))
    def test_coupled_aliases(self):
        q=self.row();u=copy.deepcopy(q)
        self.assertEqual(dimensions(q),('caption','variant','category','subcategory','quantity','container'))
        out=clean_row(q,('caption','category','quantity','subcategory'))
        self.assertEqual(out['group'],'C')
        self.assertTrue(all(not out['fields'].get(k) for key in ('subcategory','quantity') for k in DIM[key]))
        self.assertEqual(out['fields']['source_evidence_id'],'keep')
        self.assertEqual(q,u)
        self.assertEqual(clean_row(q,dimensions(q))['group'],'未分类')
        columns=sum(map(list,DIM.values()),[])
        self.assertEqual(len(columns),len(set(columns)))
    def test_hold_and_supplement(self):
        for tweak in [dict(hold='restricted'),dict(supplements=['other']),dict(group='unbound')]:
            with self.assertRaises(ValueError):dimensions(dict(self.row(),**tweak))
    def test_incomparable(self):
        def desc(q,n,group='z'):
            return dict(technical=dict(amount=q,comparable=group),signature=str(n),cells=[dict(intensity=n,reference=True)])
        self.assertEqual(compare(desc(1,2),desc(1,3)),(['inventory'],1))
        self.assertEqual(compare(desc(1,2),desc(2,3)),(['basis','inventory'],None))
        self.assertEqual(compare(desc(1,2),desc(1,2,'w')),(['comparison'],None))
        self.assertEqual(compare(desc(1,2),{'error':'parse'}),(['rejected'],None))

class GuardTests(unittest.TestCase):
    def row(self):
        return dict(name='纯味',group='饮用水',hold=None,id='product',annual=False,
         fields=dict(category='饮用水',family='瓶装水',packaging='玻璃瓶'),sources=('test',),
         level='规格',unavailable=0)
    def test_joint_missing(self):
        row=self.row()
        item,tech=profile.spec(row)
        out=analyze_one(row,profile,contract,tech,item)
        self.assertEqual(out['count'],8)
        self.assertEqual(out['retain'],[['category','container'],['container','family']])
        self.assertEqual({x['drop'] for x in out['critical']},{('container',),('family','category')})
        self.assertEqual(row,self.row())
    def test_global(self):
        self.assertEqual(retention([]),[[]])
        self.assertEqual(retention([('power','waste'),('power','materials')]),[['power'],['materials','waste']])
        with self.assertRaises(ValueError):retention([()])
    def test_copy_once(self):
        import tempfile
        with tempfile.TemporaryDirectory()as d:
            t=Path(d)/'test.json'
            save(dict(warning=True),t)
            with self.assertRaises(FileExistsError):save(dict(warning=False),t)
            self.assertIn('true',t.read_text())
        with self.assertRaises(ValueError):save({},'output.txt')

if __name__=='__main__':unittest.main()
