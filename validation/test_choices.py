"""Contract tests for a non-food numerical example and conditional package sets."""
from pathlib import Path
import sys,unittest,random,itertools,math
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.choice_frontier import Menu,scan,state
from extensions.food_choices import cells

def row(coeff,delta=0,rate=1.,label=None,point=0):
    return dict(loads=coeff,mask=delta,count=rate,label=delta if label is None else label,
           ref=point==0,point=point,id=(point,delta))
def menu(*args,shared=None):
    return Menu(args,[1.] * len(args[0]['loads']),[2.] * len(args[0]['loads']),shared)
class ChoiceTests(unittest.TestCase):
    def test_joint_interaction(self):
        a=menu(row([10]),row([7],1),row([6],2),row([3],3))
        b=menu(row([5]))
        result=scan(a,b)['reference']
        self.assertEqual(result['axis1']['min'],2.)
        self.assertEqual(result['axis2']['min'],1.)
        self.assertEqual(result['both']['status'],'reversible')
        self.assertEqual(result['both']['min'],-4.)
        self.assertEqual(result['both']['max'],10.)
        self.assertNotIn('linked',result)
    def test_exposure_and_threshold(self):
        # The smaller total comes from more equipment. One common extra
        # impact per machine can then erase the strict sign.
        a=menu(row([5],rate=5),row([3],delta=2,rate=12))
        b=menu(row([7],rate=2))
        q=scan(a,b)['reference']['both']
        self.assertEqual(q['aggregate'],2.)
        self.assertAlmostEqual(q['per_count']['level'],.4)
        self.assertEqual(q['per_count']['pair'][0],(0,2))
        self.assertAlmostEqual(scan(b,a)['reference']['both']['per_count']['level'],.4)
        self.assertIsNone(scan(menu(row([8],rate=2)),b)['reference']['both']['per_count'])
    def test_common_variable(self):
        a=menu(row([100.,2]),row([98.,2],1),shared='unknown')
        b=menu(row([100.,1]),row([98.,1],1),shared='unknown')
        out=scan(a,b)['reference']
        self.assertEqual(out['origin']['min'],1.)
        self.assertEqual(out['linked']['max'],2.)
        self.assertEqual(out['both']['min'],-3.)
        self.assertEqual(out['both']['status'],'reversible')
        self.assertEqual(out['linked']['status'],'left_higher')
    def test_distinct_operating_sets(self):
        a=menu(row([1]),row([3],point=1))
        b=menu(row([2]),row([4],point=1))
        q=scan(a,b)
        self.assertEqual(q['synchronized']['origin']['n'],2)
        self.assertEqual(q['synchronized']['both']['status'],'right_higher')
        self.assertEqual(q['independent']['both']['status'],'reversible')
        c=row([2],point=4);c['ref']=True
        self.assertIsNone(scan(a,menu(c))['synchronized']['both'])
    def test_reference_and_support(self):
        plans,rejected=cells('pet',[.3,.5,1.],['can','glass','pet'])
        self.assertEqual(dict(plans),dict(glass=[.3,.5],can=[.3,.5],pet=[.3,.5,1.]))
        self.assertEqual(set(map(tuple,rejected)),{('can',1.),('glass',1.)})
        self.assertEqual(cells('pet',[2.],('glass',))[0],[('pet',[2.])])
        with self.assertRaises(ValueError):cells('pet',[0.],())
    def test_no_closure_when_tied_or_equal(self):
        q=scan(menu(row([2])),menu(row([2])))['reference']['origin']
        self.assertNotIn('aggregate',q)
        self.assertNotIn('per_count',q)
        self.assertEqual(state(0.,1.),'touches')
        with self.assertRaises(ValueError):menu(row([math.inf]))
        with self.assertRaises(ValueError):menu(row([1.],rate=-5))
        with self.assertRaises(ValueError):scan(menu(row([1])),menu(row([1,2])))
    def test_extrema_by_enumeration(self):
        r=random.Random(11561)
        for _ in range(23):
            options=[[row([r.uniform(0.,6.)for _ in range(4)],j,r.uniform(.5,10.))for j in range(4)]
                     for _ in range(2)]
            answer=scan(*(menu(*v)for v in options))['reference']
            for key,accept in dict(origin=lambda a,b:a==b==0,axis1=lambda a,b:max(a,b)<2,axis2=lambda a,b:(a%2==b%2==0),
                    left=lambda a,b:b==0,right=lambda a,b:a==0,both=lambda a,b:True).items():
                values=[]
                for a,b in itertools.product(*options):
                    if not accept(a['mask'],b['mask']):continue
                    for f in itertools.product([1.,2.],repeat=4):
                        values.append(sum((p-q)*t for p,q,t in zip(a['loads'],b['loads'],f)))
                self.assertAlmostEqual(answer[key]['min'],min(values))
                self.assertAlmostEqual(answer[key]['max'],max(values))
if __name__=='__main__':unittest.main()
