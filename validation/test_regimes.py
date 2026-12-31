"""Synthetic closed-form tests of the shared-settings envelope."""
from pathlib import Path
import sys,unittest,itertools
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from extensions.regimes import Regions,subset

def make_synthetic(axes=('a','b'),n=2,target=.5):
    rows=[dict(key='quantity',low=1.,high=1.,normal=1.,elastic=0.),
          dict(key='observable',low=target,high=target,normal=1.,elastic=1.)]
    return Regions(list(axes),list(range(n)),rows)

class OperatingSettings(unittest.TestCase):
    def test_one_switch_needs_blending(self):
        q=make_synthetic()
        for point in itertools.product(range(2),repeat=2):q.add('activity',point,[1.,point[0]])
        d=q.investigate()
        self.assertEqual(len(d['records']),9)
        self.assertEqual(d['minimal'],['3.1','3.2'])
        self.assertEqual(d['fixed_possible'],0)
        self.assertAlmostEqual(d['axes']['a']['minimum'],.5)
        self.assertAlmostEqual(d['axes']['b']['minimum'],0.)
        self.assertEqual(d['variables'],2)

    def test_all_single_settings_sufficient(self):
        q=make_synthetic(axes=('line',),n=3,target=.7)
        for j in range(3):
            q.add('A',[j],[1.,0.]);q.add('B',[j],[1.,1.])
        d=q.investigate()
        self.assertEqual(d['minimal'],['1','2','4'])
        self.assertEqual(d['fixed_possible'],3)
        self.assertEqual(d['shared_proofs'],6)

    def test_pairwise_freedom_is_not_joint_freedom(self):
        # Either input may be fixed on its own, yet freezing both fails.
        q=make_synthetic()
        for i,j in itertools.product(range(2),repeat=2):q.add('A',[i,j],[1.,i^j])
        d=q.investigate()
        self.assertTrue(all(x['feasible'] for x in d['axes'].values()))
        self.assertEqual(d['fixed_possible'],0)
        self.assertEqual(len(d['minimal']),4)
        self.assertEqual(d['records'][d['full']]['minimum'],0.)

    def test_no_compatible_subset(self):
        q=make_synthetic(axes=('A',),target=2.)
        q.add('line',[0],[1.,.5]);q.add('line',[1],[1.,1.])
        d=q.investigate()
        self.assertFalse(d['minimal']);self.assertAlmostEqual(d['records']['3']['minimum'],1.)

    def test_no_false_blend_from_repeated_columns(self):
        q=make_synthetic(axes=('A',),n=3,target=.2)
        for j in [0,1,2]:q.add('X',[j],[1.,0.])
        q.add('Y',[2],[1.,.2])
        d=q.investigate()
        self.assertEqual(d['minimal'],['4'])
        for key,item in d['records'].items():
            for name,(ref,point)in item['witness'].items():
                self.assertTrue(int(key)&(1<<point[0]))
    def test_rows_and_corners_are_checked(self):
        q=make_synthetic();q.add('x',[1,1],[1.,.5])
        with self.assertRaises(ValueError):q.add('x',[1,1],[1.,.1])
        with self.assertRaises(ValueError):q.add('y',[1,2],[1.,.1])
        with self.assertRaises(ValueError):q.add('y',[1,1],[1.])
        self.assertFalse(subset((3,1),(1,3)))
        self.assertTrue(subset((1,2),(1,3)))
    def test_single_missing_setting_stays_empty(self):
        q=make_synthetic(axes=('A',));q.add('x',[1],[1.,.5])
        d=q.investigate()
        self.assertEqual(d['records']['1']['state'],'empty')
        self.assertEqual(d['fixed_count'],1)
        self.assertEqual(d['fixed_possible'],1)
if __name__=='__main__':unittest.main()
