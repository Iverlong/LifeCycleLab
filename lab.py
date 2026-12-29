"""Offline command line. See README.md for input boundaries."""
import os
for var in ['OPENBLAS_NUM_THREADS','MKL_NUM_THREADS','OMP_NUM_THREADS','NUMEXPR_NUM_THREADS']:
    os.environ[var]='1'
import sys,json,argparse,traceback
sys.dont_write_bytecode=True
from runtime import store,execute


def main():
    app=argparse.ArgumentParser(description='按企业目录核算出厂气候指标，保留证据边界与可重放情景')
    sub=app.add_subparsers(dest='action',required=True)
    p=sub.add_parser('freeze',help='备份并固定当前源码和运行环境');p.add_argument('name');p.add_argument('--reason',required=True)
    for code,desc in [('probe','记录一次全新输入尝试，含拒收原因'),('run','从新输入或一致的未完成断点运行')]:
        p=sub.add_parser(code,help=desc);p.add_argument('name');p.add_argument('--workspace',required=True)
        p.add_argument('--lock',required=True);p.add_argument('--annex');p.add_argument('--adapter',choices=['auto','beverage','dairy','food'],default='auto')
    p=sub.add_parser('verify',help='重验封存物');p.add_argument('name');p.add_argument('--deep',action='store_true')
    a=app.parse_args()
    if a.action=='freeze':
        out=store.freeze(a.name,a.reason)
        out={k:v for k,v in out.items()if k!='files'}
    elif a.action=='probe':
        z=execute.probe(a.name,a.workspace,a.adapter,a.lock,a.annex)
        x=z['census'];out={k:v for k,v in x.items()if k!='scope'}
        out.update(status=z['status'],rows=x['scope']['rows'],admitted=x['scope']['admitted'])
    elif a.action=='run':
        try:
            out=execute.run(a.name,a.workspace,a.adapter,a.lock,a.annex)
        except (Exception,KeyboardInterrupt) as err:
            base=store.path('runs',a.name)
            if base.is_dir()and not (base/'seal.json').exists():
                when=store.now()
                record=dict(at=when,error=type(err).__name__,detail=str(err)[:600],
                       stage=[t['stage'] for t in store.load(base/'journal.json')][-1:] if (base/'journal.json').exists()else [])
                store.save(base/'interruptions'/(when.replace(':','-')+'.json'),record)
            raise
    elif a.deep:out=execute.deep_check(a.name)
    else:
        z=store.verify(a.name)
        out=dict(ok=True,label=a.name,delivery_files=len(z['delivery']),seal=store.h(store.path('runs',a.name)/'seal.json'))
    print(json.dumps(out,ensure_ascii=False,indent=2))


if __name__=='__main__':main()

