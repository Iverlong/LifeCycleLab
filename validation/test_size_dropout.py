"""A missing single-item quantity must be removed from every redundant label."""
from pathlib import Path
import sys,unittest,copy
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.size_dropout import hide,visible
from industries import profile
from extensions.food_evidence import technical

def row(quantity):
    return dict(id='opaque',name='无添加蔗糖豆奶 '+quantity,group='植物蛋白饮料',code='do-not-read',
      annual=False,unavailable=0,level='规格',sources=('synthetic',),
      fields=dict(category='植物蛋白饮料',variant='豆奶 '+quantity,packaging='纸盒 '+quantity,
                  net_content_value='250',net_content_unit='ml',net_amount='250',net_unit='ml',
                  source_evidence_id='synthetic',specification=quantity,volume_ml='250',size=quantity))
class Quantity(unittest.TestCase):
    def test_embedded(self):
        x=row('250mL');s=copy.deepcopy(x);r=hide(x,profile)
        self.assertEqual(x,s)
        self.assertNotIn('code',r)
        self.assertFalse(profile.spec(r)[1]['explicit'])
        self.assertEqual(visible(technical(*profile.spec(r))),visible(technical(*profile.spec(x))))
        self.assertEqual(profile.spec(r)[1]['pack'],'laminate')
        self.assertTrue(profile.spec(r)[1]['no_sucrose'])
    def test_same_visible_features(self):
        ref=hide(row('250 mL'),profile)
        for size in ('０.４升','1.2L','500毫升','90g','3 kg'):
            q=row(size);q['fields']['net_amount']='7';q['fields']['volume_ml']='900'
            self.assertEqual(ref,hide(q,profile))
    def test_powder_and_frozen(self):
        for name,orig in [('全脂奶粉 500 g','kg'),('雪糕 120 mL','L')]:
            q=row('');q.update(name=name,group='食品',fields=dict(category='食品',packaging='袋装'))
            before=profile.spec(q)[1];after=profile.spec(hide(q,profile))[1]
            self.assertEqual(before['unit'],orig)
            self.assertEqual(after['unit'],'kg');self.assertFalse(after['explicit'])
            self.assertEqual(before['route'],after['route'])
    def test_opaque_code(self):
        q=row('0.25L');q['annual']=True
        h=hide(q,profile);self.assertEqual(h['sources'],q['sources'])
        q.update(code='another',brand='unrelated')
        self.assertEqual(h,hide(q,profile))
if __name__=='__main__':unittest.main()
