"""Description deletion audit, using the food adapter from an existing sealed run.

All deletions are in memory after admission. An opaque caption tests how much
technology the remaining text can still identify. It is never an admission
rule, synthetic observation, or authorization to release a product estimate.
"""
from collections import defaultdict,Counter
from copy import copy
from pathlib import Path
import math,sys,json,hashlib,gzip,re
if __package__:
    from .subset_stability import universe,row_frontiers
else:
    from subset_stability import universe,row_frontiers

BASE=Path(__file__).resolve().parents[1]
DIM={
    'caption':(),
    'variant':('variant','flavor','product_type','product_series','product_line'),
    'family':('family','product_family'),
    'category':('category','category_name','product_category'),
    'subcategory':('subcategory','sub_category'),
    'spec':('specification','spec'),
    'quantity':('net_volume_ml','volume_ml','net_content_ml','net_volume_l',
                'net_weight_g','net_mass_g','weight_g','net_content_g','net_weight_kg',
                'net_content','package_size','size','net_content_value','net_content_unit',
                'net_amount','net_unit'),
    'container':('packaging','packaging_type','package_type','pack_type','package_material','material'),
    'sugar':('is_sugar_free',), 'storage':('storage',)
}
CATEGORIES=('category','product_category','category_name','product_type')
PROPERTIES={'route':('industry','route'),'basis':('explicit','amount','unit'),
            'pack':('pack',),'recipe':('zero','lean','skim','fat_grade','no_sucrose','fruit_share','botanical'),
            'cold':('cold',),'comparison':('comparable',)}
FACETS=('rejected',*PROPERTIES,'inventory')
IGNORED={'category','method','size_source','pack_source','flags','rejected','evidence_variants'}
INVENTORY=('case','product','point','reference','technology','unit','equivalent','equivalent_unit',
           'inventory','vector','program','impact','intensity')

def ensure(valid,why):
    if not valid:raise ValueError(str(why))

def enc(x):return json.dumps(x,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def digest(raw):return hashlib.sha256(raw).hexdigest()
def sha(path):return digest(path.read_bytes())

def clean_row(original,masked):
    f=original['fields'].copy()
    for k in masked:
        for col in DIM[k]:
            if col in f:f[col]=''
    category=next((f[k] for k in CATEGORIES if f.get(k)),'未分类')
    return dict(original,fields=f,group=category,name='未提供' if 'caption'in masked else original['name'])

def dimensions(row):
    ensure(not row['hold'] and not row.get('supplements'),'unsupported admission or supplements')
    ensure(clean_row(row,())==row,'category disagrees with intake')
    return tuple(k for k,v in DIM.items() if k=='caption' or any(row['fields'].get(col) for col in v))

def technical(item,desc):
    out={k:v for k,v in desc.items() if k not in IGNORED}
    out['comparable']=item.comparable
    ensure(set(out)<=set(sum(PROPERTIES.values(),())),'new decision variable not covered')
    ensure(not desc['evidence_variants'] and not desc['rejected'],'unexpected secondary data')
    return out

def replay(lib,food,item,desc):
    # Share immutable lookup data, but isolate each alternative registry.
    fresh=copy(lib)
    for k in ('programs','parameters','sources','factors'):setattr(fresh,k,getattr(lib,k).copy())
    pid=item.key
    bundle,cov=food.run(fresh,{pid:item},{pid:desc})
    cells=bundle[pid]
    ensure(cov[pid]['planned']==len(cells) and not cov[pid]['excluded'],'uncompleted grid')
    data=[]
    for r in sorted(cells,key=lambda t:t['case']):
        ensure(all(math.isclose(a,b,rel_tol=1.e-10,abs_tol=1.e-10) for a,b in r['balances'].values()),'mass or energy')
        data.append({k:r[k] for k in INVENTORY})
    return data

def characterize(data):
    ref,=[v for v in data if v['reference']]
    supports=[(x['point'],x['reference'],x['equivalent_unit'],x['equivalent'],x['inventory'])for x in data]
    # The case ID is only meaningful inside one local plan, never between variants.
    return dict(cells=data,reference=ref['case'],signature=digest(enc(supports)))

def compare(before,after):
    if 'error' in after:return ['rejected'],None
    a,b=before['technical'],after['technical']
    flags=[key for key,fields in PROPERTIES.items() if any(a.get(k)!=b.get(k) for k in fields)]
    if after['signature']!=before['signature']:flags.append('inventory')
    # Require identical reference flow AND comparison class for a numerical delta.
    if set(flags)&{'comparison','route','basis'}:return flags,None
    def val(t):return next(x['intensity'] for x in t['cells'] if x['reference'])
    return flags,val(after)-val(before)

def audit_row(row,spec,lib,food,profile,contract,inventory):
    names=dimensions(row)
    sessions={};seq=[];values=[];delta=[];base=None
    for mask,removed in enumerate(universe(names)):
        changed=clean_row(row,removed)
        try:
            item,desc=profile.spec(changed)
            if mask==0:ensure(desc==spec,'unmodified descriptor drift')
            key=technical(item,desc);code=digest(enc(['technology',key]))
        except contract.ContractError as ex:
            key=None;code=digest(enc(['parse',str(ex)]))
            sessions[code]=dict(error=str(ex),phase='parse')
        if code not in sessions:
            try:
                grid=replay(lib,food,item,desc)
                sessions[code]=dict(technical=key,**characterize(grid))
            except contract.ContractError as ex:
                sessions[code]=dict(technical=key,error=str(ex),phase='grid')
        row_data=sessions[code]
        if mask==0:
            base=row_data
            ensure('error'not in base and len(base['cells'])==len(inventory),'control')
            for v in base['cells']:
                old=inventory[v['case']]
                ensure(all(old[k]==v[k] for k in INVENTORY if k!='case'),'control activity drift')
        changes,offset=compare(base,row_data)
        seq.append(code);values.append(changes);delta.append(offset)
    return dict(dims=names,variants=sessions,lookup=seq,changes=values,delta=delta,
                sets=row_frontiers(values,FACETS))

def execute(label,target):
    ensure(re.fullmatch(r'[a-z0-9-]+',label),'invalid label')
    root=BASE/'runs'/label;target=target.resolve()
    ensure((BASE/'runs') not in target.parents and (BASE/'releases') not in target.parents,'immutable input')
    seal=json.loads((root/'seal.json').read_bytes())
    release=BASE/'releases'/seal['software']['label']
    src=(release/'source').resolve()
    ensure(release.parent==BASE/'releases' and seal['label']==label,'invalid archive')
    ensure(sha(release/'lock.json')==seal['software']['lock'],'archive digest')
    ensure({p.relative_to(src).as_posix():sha(p) for p in src.rglob('*') if p.is_file()}==
           json.loads((release/'lock.json').read_bytes())['files'],'unbound archive')
    sys.path.insert(0,str(src))
    from runtime import execute as pipeline,workspace
    from industries import food,profile,beverage,dairy,factory,packaging
    from core import contract,model
    for mod in (pipeline,workspace,contract,model,food,profile,beverage,dairy,factory,packaging):
        ensure(Path(mod.__file__).resolve().is_relative_to(src),'wrong source')
    def doc(key):
        path='docs/'+key+'.json';b=(root/'delivery'/path).read_bytes()
        ensure(digest(b)==seal['delivery'][path],path)
        return json.loads(b)
    raw=workspace.fetch(root/'inputs')
    ensure({k:digest(v) for k,v in raw.items()}==seal['inputs'],'catalog-only runs required')
    w,lib,_,_,items,specs,gaps=pipeline.prepare(raw,'auto')
    ensure(enc(w['catalog'])==enc(doc('catalog')) and specs==doc('profiles') and set(items)==set(specs),'control profile')
    old=defaultdict(dict)
    for case,v in doc('inventory').items():old[v['product']][case]=v
    ensure(set(old)==set(items) and not set(gaps)&set(items),'admission drift')
    rows={};counts=Counter()
    for pid in sorted(items):
        row=w['catalog'][pid];q=audit_row(row,specs[pid],lib,food,profile,contract,old[pid])
        rows[pid]=q;counts['masks']+=len(q['lookup']);counts['control']+=len(old[pid])
        for v in q['variants'].values():
            if 'error' in v:counts[v['phase']]+=1
            else:counts['grids']+=1;counts['cells']+=len(v['cells'])
    result=dict(schema='descriptor-stability/1',label=label,seal=sha(root/'seal.json'),software=seal['software'],
                scripts={x:sha(BASE/'extensions'/x) for x in ('food_evidence.py','subset_stability.py')},
                counts=counts,omitted=gaps,rows=rows)
    bits=gzip.compress(enc(result),compresslevel=6,mtime=0)
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists():ensure(sha(target)==digest(bits),'earlier audit differs')
    else:
        with target.open('xb') as f:f.write(bits)
    print(label,len(items),len(gaps),dict(counts),digest(bits),flush=True)

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('python -B extensions/food_evidence.py RUN OUTPUT.json.gz')
    execute(sys.argv[1],Path(sys.argv[2]))
