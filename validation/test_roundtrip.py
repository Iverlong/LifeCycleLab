"""Self-contained temporary integration control: workflow interruption, immutable resume, duplicate defence."""
from pathlib import Path
import tempfile,unittest,sys,shutil,os
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from test_io import dataset
from core.contract import ContractError
from runtime import execute,store
from check_delivery import check

class Roundtrip(unittest.TestCase):
    @unittest.skipUnless(os.getenv('CHECK_NATIVE'),'native adapter')
    def test_interrupted(self):
        area=ROOT/'validation'/'.scratch'
        area.mkdir(exist_ok=True,parents=True)
        with tempfile.TemporaryDirectory(dir=area)as name:
            fake=Path(name)
            for f in store.code():
                (fake/f).parent.mkdir(parents=True,exist_ok=True)
                shutil.copyfile(ROOT/f,fake/f)
            rows=['a,无糖茶饮料 300 mL,茶饮料,src,当年产品有据','b,乌龙茶饮料 350 mL,茶饮料,src,当年产品有据',
                  'c,草本茶味复合含片,营养与其他食品,src,当年产品有据','d,无盐黄油 150 g,乳制品,src,未确认']
            f=dict(scope='site',source_evidence_ids=['src'],valid_period='2015',locator='table')
            measures=[dict(f,unit='t',withdrawal=3500,water_intensity=dict(value=2.7,unit='t/t产品')),
                      dict(f,unit='tCO2e',scope_1_plus_2=215.3,combined_intensity=dict(value=156.71,unit='kgCO2e/t产品')),
                      dict(f,unit='MWh',grid_electricity=110.,solar_generation=8.)]
            raw=dataset(changes={'shared_facts':measures},rows=rows)
            for k,v in raw.items():store.write_bytes(fake/'source'/k,v)
            saved=execute.analyses
            with patch.object(store,'ROOT',fake):
                store.freeze('check','synthetic')
                args=('trial',fake/'source','auto','check')
                execute.probe(*args)
                with patch.object(execute,'analyses',side_effect=KeyboardInterrupt):
                    with self.assertRaises(KeyboardInterrupt):execute.run(*args)
                run=fake/'runs/trial'
                ck=store.h(run/'checkpoint.json')
                self.assertFalse((run/'seal.json').exists())
                with patch.object(execute.tidas,'solve_many',side_effect=AssertionError('running the same engine batch twice')):
                    result=execute.run(*args)
                self.assertEqual(ck,store.h(run/'checkpoint.json'))
                self.assertEqual(result['rows'],4)
                self.assertEqual(result['gaps'],1)
                v=execute.deep_check('trial')
                self.assertEqual(v['native'],result['models'])
                self.assertEqual(check(run)['models'],result['models'])
                with self.assertRaises(ContractError):execute.run(*args)
                store.write_bytes(run/'delivery/docs/cards.json',b'{}')
                with self.assertRaises(ContractError):store.verify('trial')
if __name__=='__main__':unittest.main()
