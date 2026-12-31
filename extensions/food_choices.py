"""Replay the archived food adapter at the finite, supportable packaging cells.

This extra experiment is downstream of the sealed production run. The only
additional engineering restriction is the admissible family table, inherited
from the material-only comparison. No research findings are inputs.
"""
import sys,math,json,gzip,hashlib,re
from collections import Counter,defaultdict
from pathlib import Path

BASE=Path(__file__).resolve().parents[1]
# Domain of the existing packaging equations. Keep only original size nodes,
# including when exploring another container. Do not extrapolate a new one.
LIMITS={'can':(.25,.5),'glass':(.25,.75),'pet':(.30,1.),'hdpe':(.25,1.),'freshbox':(.20,1.),'laminate':(.20,1.)}
CLASSES=[
 (('carbonated','sparkling_water'),('can','glass','pet')),
 (('purified','sterile','mineral','water'),('glass','pet')),
 (('tea','coffee','herbal','fruittea','flavoured','functional'),('glass','can','pet','laminate')),
 (('juice','pressed','fruitdrink','grain','grainlatte','plant','latte','milktea','milkdrink','milk'),('glass','laminate','pet','hdpe')),
 (('pasteurized',),('glass','freshbox','hdpe')),
]
OPTIONS={r:formats for routes,formats in CLASSES for r in routes}

def need(cond,msg):
    if not cond:raise ValueError(str(msg))
def close(a,b):return math.isclose(a,b,abs_tol=1.e-10,rel_tol=1.e-10)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def enc(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def hashed(p):return sha(p.read_bytes())
def save(out,data):
    bits=gzip.compress(enc(data),compresslevel=5,mtime=0)
    out.parent.mkdir(exist_ok=True,parents=True)
    if out.exists():need(sha(bits)==hashed(out),'prior result differs')
    else:
        with out.open('xb') as f:f.write(bits)
    print(out,len(bits),sha(bits),flush=True)

def cells(original,sizes,suggested):
    plans=[];excluded=[]
    for code in sorted({*suggested,original}):
        targets=[]
        for each in sorted(set(sizes)):
            need(0<each<math.inf,'size')
            if code!=original:
                lo,hi=LIMITS[code]
                if not lo-1.e-12<=each<=hi+1.e-12:
                    excluded.append([code,each]);continue
            targets.append(each)
        if targets:plans.append((code,targets))
    return plans,excluded

def execute_for(run,out):
    need(re.fullmatch('[a-z0-9-]+',run),'invalid run')
    root=BASE/'runs'/run;out=out.resolve()
    need((BASE/'runs')not in out.parents and (BASE/'releases')not in out.parents,'immutable inputs')
    raw=(root/'seal.json').read_bytes();seal=json.loads(raw)
    release=BASE/'releases'/seal['software']['label']
    need(release.parent==BASE/'releases'and seal['label']==run,'frozen batch')
    need(hashed(release/'lock.json')==seal['software']['lock'],'changed lock')
    src=release/'source'
    need({q.relative_to(src).as_posix():hashed(q)for q in src.rglob('*')if q.is_file()}==
         json.loads((release/'lock.json').read_bytes())['files'],'unbound archive')
    sys.path.insert(0,str(src))
    from core import contract,model
    from industries import factory,beverage,dairy,packaging,profile
    from runtime import execute,workspace,tables
    for module in (contract,model,profile,factory,dairy,beverage,packaging,execute,workspace,tables):
        need(Path(module.__file__).resolve().is_relative_to(src),'wrong source')
    inp=workspace.fetch(root/'inputs')
    need({k:workspace.sha(v)for k,v in inp.items()}==seal['inputs'],'requires original workspace only')
    def doc(key):
        path='docs/'+key+'.json';b=(root/'delivery'/path).read_bytes()
        need(sha(b)==seal['delivery'][path],path)
        return json.loads(b)
    w,lib,ann,ledger,items,specs,gaps=execute.prepare(inp,'auto')
    need(specs==doc('profiles') and set(items)==set(specs),'technical drift')
    inv=doc('inventory');act=doc('activities');old=doc('parameters');factors=doc('factors')
    rows={};skips={};programs={};templates={};profiles={}
    by_product=defaultdict(list);counts=Counter()
    for j,t in inv.items():by_product[t['product']].append(j)
    need(set(by_product)==set(items),'uncovered item')
    for n,(pid,spec) in enumerate(sorted(specs.items()),1):
        cat=spec['pack'];solid=spec['route']in profile.DRY
        unit='kg'if solid else 'L';slot='/mass'if solid else '/volume'
        explicit=spec['explicit'];key=None if explicit else 'format/unknown/'+cat+slot
        suggest=OPTIONS.get(spec['route'],())if spec['pack_source']=='容器代理'else ()
        need(not(solid and suggest),'liquid alternatives only')
        profiles[pid]=dict(size_source=key,package=cat,size_unit=unit,proposed=list(suggest))
        for case in sorted(by_product[pid]):
            t=inv[case];point=t['point'];base=act[t['result']];before=base['meters']
            need(point['evidence']=='catalog' and t['product']==pid,'supplements not merged')
            amount=before['product'if solid else 'volume'];size0=amount/before['units']
            if explicit:
                need(close(before['units'],1.),'piece count');sizes=[size0]
            else:
                sizes=old[key]['values'];need(close(size0,sizes[1]),'changed reference');size0=sizes[1]
            sets,missing=cells(cat,sizes,suggest);skips[case]=missing
            counts['skipped']+=len(missing);counts['cases']+=1
            found=0;variants=[]
            for code,targets in sets:
                desc=dict(spec,pack=code,version='catalog',underlying=[])
                d=factory.Process(lib,items[pid],point,desc)
                (dairy if desc['industry']=='dairy'else beverage).build(d)
                packaging.packing(d);auto=d.finish();pr=auto['program']
                if code==cat:need(pr==t['program'] and auto['vector']==t['vector'],'baseline vector')
                lookup=None if explicit else 'format/unknown/'+code+slot
                if lookup:
                    lo,mid,hi=lib.parameters[lookup]['values']
                    if code!=cat:need((lo,hi)==LIMITS[code],'alternative range drift')
                for size in targets:
                    if lookup:need(lo-1.e-12<=size<=hi+1.e-12,'outside engineering domain')
                    v=auto if not lookup or size==mid else model.evaluate(lib,items[pid],point,pr,overrides={lookup:size})
                    need(all(close(x,y) for x,y in v['balances'].values()),'unclosed activity')
                    m=v['meters']
                    need(close(m['units']*size,amount),'reference mismatch')
                    for meter in ('product','volume','batch','water','municipal','sewer','raw_milk','fuel','food_inputs'):
                        need(close(m.get(meter,0.),before.get(meter,0.)),meter)
                    for term in v['terms']:
                        if term['group']=='上游原料':need(close(term['quantity'],base['quantities'].get(term['key'],0.)),'upstream')
                    need(t['unit']==v['unit']and t['equivalent_unit']==v['equivalent_unit']and close(t['equivalent'],v['equivalent']),'normalization')
                    same_size=close(size,size0);mask=int(not same_size)+2*int(code!=cat)
                    if mask==0:
                        found+=1
                        need(t['vector']==v['vector']and t['inventory']==v['inventory']and close(t['intensity'],v['intensity']),'reference drift')
                    counts['m'+str(mask)]+=1
                    variants.append(dict(program=pr,size=size,pack=code,override=lookup,mask=mask,
                         vector=v['vector'],count=m['units'],central=v['intensity'],coef=v['coefficients']))
            need(found==1,'bad coverage')
            rows[case]=variants
        # Compress expression graphs by structure, retaining source and binding identity.
        packed=tables.pack_rules(lib)
        for pattern,data in packed['patterns'].items():
            need(templates.setdefault(pattern,data)==data,'pattern collision')
        for code,ref in packed['bindings'].items():
            need(programs.setdefault(code,ref)==ref,'program collision')
        lib.programs.clear()
        if n%25==0:print(run,n,dict(counts),flush=True)
    need(all(lib.factors[j]['values']==v['values']for j,v in factors.items()),'unsupported factor')
    need(all(v==old[j]for j,v in lib.parameters.items() if j in old),'parameter conflict')
    print(run,len(specs),dict(counts),len(programs),len(templates),flush=True)
    save(out,dict(schema='food-choices/1',implementation=hashed(Path(__file__)),seal=sha(raw),
       lock=seal['software']['lock'],features=profiles,variants=rows,excluded=skips,
       bindings=programs,patterns=templates,parameters=lib.parameters,counts=counts))

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('food_choices.py run new.json.gz')
    execute_for(sys.argv[1],Path(sys.argv[2]))
