"""Local pre-flight check on admitted catalog descriptions before product model generation.

Pins the active release. Does not enter the evaluator, use past enterprises, read
past findings or export raw source records. Technical sensitivity only.
"""
from pathlib import Path
from collections import Counter
import argparse,json,sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from extensions.food_evidence import DIM,PROPERTIES,clean_row,dimensions,technical,sha
from extensions.subset_stability import frontier,universe
LABELS=dict(caption='品名',variant='款型',family='系列',category='大类',subcategory='子类',
       spec='规格说明',quantity='净含量',container='容器',sugar='糖标识',storage='贮存')
EFFECTS=dict(rejected='工艺无法识别或不符合条件',route='工艺',basis='参考量',pack='容器',recipe='配方线索',cold='冷藏',comparison='可比组')

def retention(cuts):
    # Hit every minimal loss set. Monotone coverage is a property of keeping
    # evidence, not of what the classifier does after dropping even more.
    cuts={frozenset(c) for c in cuts}
    if frozenset() in cuts:raise ValueError('empty cut')
    fields=sorted(set().union(*cuts))
    result=[]
    for t in sorted(universe(fields),key=lambda a:(len(a),a)):
        s=set(t)
        if all(s & c for c in cuts) and not any(set(r)<=s for r in result):
            result.append(list(t))
    return result

def analyze_one(row,profile,contract,desc,item):
    dims=tuple(k for k in dimensions(row) if k!='caption')
    before=technical(item,desc);cases=[];masks=universe(dims)
    for i,drop in enumerate(masks):
        try:
            other,alt=profile.spec(clean_row(row,drop))
            after=technical(other,alt)
            changed=[k for k,group in PROPERTIES.items() if any(before.get(t)!=after.get(t) for t in group)]
            cases.append(dict(drop=drop,effects=changed,after=after if changed else None))
        except contract.ContractError as err:
            cases.append(dict(drop=drop,effects=['rejected'],reason=str(err)))
    cube=frontier([bool(q['effects']) for q in cases])
    at=[cases[j] for j in cube['cuts']]
    keep=retention([x['drop'] for x in at])
    if set(tuple(sorted(masks[k]))for k in cube['retain'])!=set(map(tuple,keep)):
        raise ValueError('protection sets')
    return dict(dims=dims,count=len(cases),before=before,critical=at,retain=keep,
        affected=[k for k in EFFECTS if any(k in v['effects'] for v in cases)],
        restorations=[masks[i] for i in cube['restorations']])

def inspect(workspace,lock):
    from runtime import store,execute
    from runtime.workspace import fetch,sha as fingerprint
    from industries import profile
    from core import contract
    pinned=store.locked(lock)
    raw=fetch(Path(workspace))
    w,_,_,_,items,profiles,gaps=execute.prepare(raw,'auto')
    out={};cnt=Counter();cuts=[]
    for pid,row in w['catalog'].items():
        basic=dict(line=row['line'])
        if pid in gaps:
            out[pid]={**basic,'status':'excluded','reason':gaps[pid]}
            cnt['excluded']+=1;continue
        a=analyze_one(row,profile,contract,profiles[pid],items[pid])
        stat='sensitive' if a['critical'] else 'unchanged'
        out[pid]=dict(**basic,status=stat,**a);cnt[stat]+=1;cnt['combinations']+=a['count']
        for x in a['critical']:cuts.append(x['drop'])
    return dict(schema='preflight/1',inputs={k:fingerprint(v)for k,v in raw.items()},lock=pinned['lock'],release=lock,
                modules={f:sha(ROOT/'extensions'/f) for f in ('catalog_guard.py','food_evidence.py','subset_stability.py')},
                counts=dict(cnt),rows=out,retain=retention(cuts))

def describe(sets):
    return ' 或 '.join('、'.join(LABELS[k] for k in t) if t else '未发现对可选列的依赖' for t in sets)

def save(data,target):
    target=Path(target)
    if target.suffix!='.json' or any((ROOT/k).resolve() in target.resolve().parents for k in ('runs','releases')):
        raise ValueError('请在封存目录外指定一个新的 JSON 文件')
    target.parent.mkdir(exist_ok=True,parents=True)
    with target.open('x',encoding='utf8')as f:
        json.dump(data,f,ensure_ascii=False,sort_keys=True,indent=1,allow_nan=False)
        f.write('\n')

if __name__=='__main__':
    cli=argparse.ArgumentParser(description='检验哪些描述缺失会令原工艺、配方或参考量发生变化。全程保留品名与准入证据。')
    for arg in ('workspace','lock','out'):cli.add_argument('--'+arg,required=True)
    args=cli.parse_args()
    result=inspect(args.workspace,args.lock);save(result,args.out)
    q=result['counts']
    print(len(result['rows']),'行，',q.get('excluded',0),'行不进入建模，',q.get('sensitive',0),'行对可选字段敏感。')
    print('保留品名、唯一标识、范围和所有证据后，为复现技术选择，特别核实以下可选列组。')
    print(describe(result['retain']) if q.get('combinations',0) else '无可用记录')
    print('该诊断仅覆盖已经填写的字段。缺失仍可能引起共同偏差，不据此删列。')
