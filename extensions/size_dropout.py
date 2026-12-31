"""Withhold net content wherever it appears before generating a proxy package.

An in-sample diagnostic, with an already frozen adapter. Size labels are opened
only after each unknown-size model has been generated. No fitting or web access.
"""
from pathlib import Path
import unicodedata,re,sys,json,gzip,hashlib,math
from collections import Counter
if __package__:from .food_evidence import DIM,technical
else:from food_evidence import DIM,technical
ROOT=Path(__file__).resolve().parents[1]
def need(flag,msg):
    if not flag:raise ValueError(str(msg))
def enc(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
def digest(x):return hashlib.sha256(x).hexdigest()
def sha(p):return digest(p.read_bytes())
def near(a,b):return math.isclose(a,b,rel_tol=1.e-9,abs_tol=1.e-10)
def hide(row,profile):
    """Remove typed quantity aliases and text tokens without referring to their values."""
    def clean(s):
        z=unicodedata.normalize('NFKC',str(s or '')).strip()
        return profile.SIZE.sub(' ',z).strip()
    plain={k for group,subset in DIM.items() if group!='quantity' for k in subset}
    # Transfer no free-form notes, product codes or inventory metadata into selection.
    f={k:clean(row['fields'][k])for k in sorted(plain) if row['fields'].get(k)}
    category=next((f.get(t)for t in ('category','product_category','category_name','product_type') if f.get(t)),'未分类')
    cleaned=dict(name=clean(row['name'])or '未提供',group=category,fields=f)
    for key in ('id','sources','annual','level','unavailable'):cleaned[key]=row[key]
    return cleaned

def visible(value):
    return {k:v for k,v in value.items()if k not in ('unit','explicit','amount')}

def generate(label,out):
    need(re.fullmatch('[a-z0-9-]+',label),'run')
    path=ROOT/'runs'/label
    out=out.resolve()
    need(not any((ROOT/k) in out.parents for k in ('releases','runs')),'frozen source')
    seal=json.loads((path/'seal.json').read_bytes());release=ROOT/'releases'/seal['software']['label']
    src=release/'source'
    need(release.parent==ROOT/'releases' and sha(release/'lock.json')==seal['software']['lock'],'release')
    need({q.relative_to(src).as_posix():sha(q)for q in src.rglob('*') if q.is_file()}==json.loads((release/'lock.json').read_bytes())['files'],'archive')
    sys.path.insert(0,str(src))
    from core import contract,model
    from runtime import workspace,execute,tables
    from industries import food,profile,factory,dairy,beverage,packaging
    for mod in (model,contract,workspace,execute,tables,food,profile,factory,dairy,beverage,packaging):
        need(Path(mod.__file__).resolve().is_relative_to(src),'wrong archive')
    files=workspace.fetch(path/'inputs')
    need({k:digest(raw)for k,raw in files.items()}==seal['inputs'],'requires original project, no supplements')
    def doc(key):
        key='docs/'+key+'.json';raw=(path/'delivery'/key).read_bytes()
        need(digest(raw)==seal['delivery'][key],key)
        return json.loads(raw)
    w,lib,_,_,all_items,specs,gaps=execute.prepare(files,'auto')
    cat=doc('catalog')
    need(enc(w['catalog'])==enc(cat) and specs==doc('profiles'),'input drift')
    subjects=sorted(k for k,d in specs.items()if d['explicit'])
    output={};stats=Counter();support={};rules={}
    for pid in subjects:
        features=hide(cat[pid],profile)
        try:
            item,masked=profile.spec(features)
        except contract.ContractError as err:
            output[pid]=dict(issue=str(err));stats['rejected']+=1;continue
        need(not masked['explicit']and profile.size(features)[1]is None,'unmasked quantity')
        trial=technical(item,masked)
        try:
            records,_=food.run(lib,{pid:item},{pid:masked})
        except contract.ContractError as err:
            output[pid]=dict(issue=str(err));stats['rejected']+=1;continue
        dry=masked['route']in profile.DRY
        u='kg'if dry else 'L'
        target='format/unknown/'+masked['pack']+('/mass' if dry else '/volume')
        low,central,high=lib.parameters[target]['values']
        case_data={}
        for row in records[pid]:
            outputs=[]
            for level in (low,central,high):
                d=model.evaluate(lib,item,row['point'],row['program'],overrides={target:level})
                if level==central:need(row['vector']==d['vector'],'replay of default')
                need(all(near(a,b) for a,b in d['balances'].values()),'mass balance')
                amount=d['meters'];need(near(amount['units']*level,amount['product'if dry else 'volume']),'units')
                outputs.append(dict(vector=d['vector'],impact=d['impact'],meters=amount,services=d['services']))
            case_data[row['case']]=dict(program=row['program'],reference=row['reference'],point=row['point'],nodes=outputs)
        info=tables.pack_rules(lib)
        for g,r in info['patterns'].items():need(rules.setdefault(g,r)==r,'program hash')
        for g,r in info['bindings'].items():need(support.setdefault(g,r)==r,'input bindings')
        lib.programs.clear()
        before=technical(all_items[pid],specs[pid])
        if visible(before)!=visible(trial):
            output[pid]=dict(issue='去掉净量后其他技术线索同时发生变化，不能只归因于净量')
            stats['other']+=1;continue
        output[pid]=dict(redacted=digest(enc(features)),technical=trial,cases=case_data,axis=target,unit=u)
        stats['matched']+=1;stats['cases']+=len(case_data);stats['nodes']+=len(case_data)*3
    before=doc('parameters')
    # Only the withheld reference amount changes from an observed piece
    # to one declared mass or volume. Do not modify the original library.
    references={'basis/'+k+'/reference':v['technical']['unit'] for k,v in output.items()if 'technical'in v}
    for k,v in lib.parameters.items():
        if k in references:
            need(k in before and v==dict(before[k],values=[1.]*3,unit=references[k],role='assumption',grade='E5'),'hidden basis')
        elif k in before:need(v==before[k],'parameter drift '+k)
        else:need(k.startswith(('format/unknown/','pack/')),'new parameter '+k)
    need(all(v['values']==lib.factors[k]['values'] for k,v in doc('factors').items()),'supplier drift')
    packet=dict(schema='quantity-loss/1',label=label,seal=sha(path/'seal.json'),lock=seal['software']['lock'],
       program=sha(Path(__file__)),mask=sha(Path(__file__).with_name('food_evidence.py')),stats=stats,
       eligible=len(subjects),available=len(all_items),omitted=len(gaps),results=output,
       patterns=rules,bindings=support,parameters=lib.parameters)
    data=gzip.compress(enc(packet),mtime=0)
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():need(sha(out)==digest(data),'attempt to replace prior run')
    else:
        with out.open('xb')as f:f.write(data)
    print(label,len(subjects),dict(stats),flush=True)
if __name__=='__main__':generate(sys.argv[1],Path(sys.argv[2]))
