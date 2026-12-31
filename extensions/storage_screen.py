"""Post-release food storage evidence checks. Read only the specified frozen run and its locked inputs."""
import json,re,gzip,sys,hashlib,unicodedata,math
from pathlib import Path
from collections import Counter,defaultdict
from dataclasses import replace
BASE=Path(__file__).resolve().parents[1]
FIELDS=('category','category_name','product_category','family','product_family','official_menu',
        'sub_category','subcategory','variant','product_type','storage','storage_condition',
        'storage_temperature','temperature','segment','cold_chain','product_line')
CUES={
 'frozen':r'冷冻(?:储存|保存|贮藏|食品|饮品|产品)?|冷凍|\bfrozen\b',
 'cold':r'冷藏|低温|低溫|需冷链|\brefrigerat(?:e|ed|ion)\b|\bchilled\b|\bkeep cold\b',
 'shelf':r'常温|常溫|无需冷藏|不需冷藏|免冷藏|\bambient\b|\bshelf[ -]?stable\b|\broom temperature\b|\bno refrigeration\b'}
NO_COLD=r'无需冷藏|不需冷藏|免冷藏|\bno refrigeration\b'
PROCESS=r'(低温|低溫)(?:慢|冷)?(?:烘|萃取|压榨|杀菌|浓缩|处理|提取|发酵|研磨|干燥|加工|均质|蒸馏)|冷冻干燥|\blow.temperature (?:extraction|drying|brewing)\b'
LATER=r'(开封后|开启后|打开后|开盖后|开瓶后).{0,12}(冷藏|低温|常温)|refrigerate after opening'
def need(ok,msg):
    if not ok:raise ValueError(str(msg))
def close(a,b):return math.isclose(a,b,abs_tol=2e-11,rel_tol=1e-9)
def pack(d):return json.dumps(d,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()
def sha(f):return hashlib.sha256(Path(f).read_bytes()).hexdigest()
def read(f):return json.loads(Path(f).read_bytes())
def load(f):return json.loads(gzip.decompress(Path(f).read_bytes()))
def save(f,d):
    f=Path(f).resolve()
    need((BASE/'review/storage').resolve()in f.parents,'choose a distinct directory under review/storage')
    f.parent.mkdir(parents=True,exist_ok=True)
    body=gzip.compress(pack(d),mtime=0)
    if f.exists():need(f.read_bytes()==body,'output already bound to other inputs')
    else:
        with f.open('xb')as w:w.write(body)
def sources(row):
    result={}
    for field,t in {'name':row.get('name'),**{k:row.get('fields',{}).get(k)for k in FIELDS}}.items():
        if not isinstance(t,str):continue
        value=unicodedata.normalize('NFKC',t).casefold()
        value=re.sub(LATER+'|'+PROCESS,' ',value)
        hints=[]
        for tag,pattern in CUES.items():
            cleaned=re.sub(NO_COLD,' ',value) if tag=='cold' else value
            if re.search(pattern,cleaned):hints.append(tag)
        if hints:result[field]=sorted(hints)
    return result
def classify(row,profile):
    if not profile:return dict(status='held',evidence={},model=None,signal=None)
    found=sources(row)
    tags={v for values in found.values()for v in values}
    model='cold'if profile['cold']else'shelf'
    tag=next(iter(tags)) if len(tags)==1 else None
    if not tags:status='unknown'
    elif len(tags)>1:status='mixed'
    elif tag=='frozen' or profile['route'] in ('frozen','waterice'):status='frozen_review'
    elif tag==model:status='consistent'
    elif profile.get('evidence_variants'):status='variant_review'
    else:status='opposite'
    return dict(status=status,evidence=found,model=model,signal=tag)

def activated(program,drivers):
    # Only initial driver selection uses plant electricity. One chosen driver
    # can also feed upstream purchased processes when the site meter stays fixed.
    return {row[1] for row in program['nodes'] if row[0]=='read' and row[1] in drivers}

def archive(name):
    need(re.fullmatch(r'[a-z][a-z0-9_-]+',name),'run name')
    root=BASE/'runs'/name;seal=read(root/'seal.json')
    need(seal['label']==name and seal['software']['label'].isalnum(),'invalid source label')
    def doc(tag):
        sub='docs/'+tag+'.json';path=root/'delivery'/sub
        need(sha(path)==seal['delivery'][sub],'source changed '+tag)
        return read(path)
    return root,seal,doc
def run(name,dest):
    root,seal,doc=archive(name)
    release=BASE/'releases'/seal['software']['label'];src=release/'source'
    need(sha(release/'lock.json')==seal['software']['lock'] and
         {f.relative_to(src).as_posix():sha(f)for f in src.rglob('*')if f.is_file()}==read(release/'lock.json')['files'],'release')
    sys.path.insert(0,str(src))
    from core import contract,model
    from runtime import execute,workspace
    from industries import food,profile,dairy,beverage,factory,services
    for unit in (contract,model,execute,workspace,food,profile,dairy,beverage,factory,services):
        need(Path(unit.__file__).resolve().is_relative_to(src),'wrong implementation')
    inputs=workspace.fetch(root/'inputs')
    need({k:hashlib.sha256(v).hexdigest()for k,v in inputs.items()}==seal['inputs'],'requires three standard inputs')
    w,lib,_,_,items,profiles,gaps=execute.prepare(inputs,'auto')
    catalog=doc('catalog');inv=doc('inventory');act=doc('activities')
    need(pack(w['catalog'])==pack(catalog)and profiles==doc('profiles')and set(catalog)==set(gaps)|set(profiles),'different adapter outcome')
    obs={k:dict(**classify(row,profiles.get(k)),line=row['line'])for k,row in catalog.items()}
    counts=Counter(z['status']for z in obs.values());cases={};rebuild={}
    alt={k:v['signal']for k,v in obs.items()if v['status']=='opposite'}
    need(set(inv[k]['product']for k in inv)==set(items),'catalog coverage')
    params=doc('parameters');factors=doc('factors')
    new_products={};drivers=set();touch=defaultdict(set)
    for pid,signal in sorted(alt.items()):
        item=items[pid]
        need(item.labels['storage']==obs[pid]['model'] and item.comparable.endswith('/'+item.labels['storage']),'no explicit class')
        # Metadata describes a possible use class, not proof of storage at the factory.
        candidate=replace(item,labels=dict(item.labels,storage=signal),comparable=item.comparable.rsplit('/',1)[0]+'/'+signal)
        other=dict(profiles[pid],cold=signal=='cold')
        result,_=food.run(lib,{pid:candidate},{pid:other})
        new_products[pid]=candidate
        obs[pid]['suggested_class']=candidate.comparable
        for x in result[pid]:
            k=x['case']
            need(k not in rebuild and inv[k]['point']==x['point'] and x['reference']==inv[k]['reference']and
                 x['product']==inv[k]['product']and x['technology']['storage']==signal,'case drift')
            rebuild[k]=x
    need(set(rebuild)=={k for k,x in inv.items() if x['product']in alt},'not all choices tested')
    if alt:
        base,_=food.run(lib,items,profiles)
        original={x['case']:x for batch in base.values()for x in batch}
        need(set(original)==set(inv),'incomplete physical cases')
        for k,ex in original.items():
            old=inv[k]
            need(old['vector']==ex['vector'] and close(old['impact'],ex['impact'])and
                 old['program']==ex['program'] and ex['meters']==act[old['result']]['meters'],'failed control '+k)
        for par,e in lib.parameters.items():
            need(par in params and params[par]==e,'unregistered or changed parameter '+par)
        for k in factors:
            need(factors[k]['values']==lib.factors[k]['values'],'new supplier')
        for k,ex in {**original,**{q+'-trial':v for q,v in rebuild.items()}}.items():
            pr=ex['program']
            if pr not in touch:
                for (u,i),targets in model.dependencies(lib.programs[pr]).items():
                    if 'meters/plant_electricity' in targets and params[u]['unit']in ('kWh/kg','kWh/piece','kWh/kg/day','day') and len(set(params[u]['values']))>1:
                        touch[pr].add(u)
            if ex['product'] in alt:drivers.update(touch[pr])
        print(name,'replayed',len(original),'alternatives',len(rebuild),'drivers',sorted(drivers),flush=True)
        coeff={k:v['values'][1]for k,v in factors.items()}
        def numeric(x):
            pr=x['program'];rule=lib.programs[pr];old=x['meters']
            delta={}
            for u in sorted(activated(rule,drivers)):
                for slot in (0,2):
                    q=params[u]['values'][slot]
                    flows,meters,bals=model.replay(rule,lib.parameters,{u:q})
                    for field in old:
                        if field!='plant_electricity':need(close(old[field],meters[field]),'indirect meter response '+field)
                    impact=math.fsum(am*coeff[rule['flows'][k]['source']] for k,am in flows.items())
                    delta[u+'@'+str(slot)]=[meters['plant_electricity']-old['plant_electricity'],impact-x['impact']]
            return dict(power=old['plant_electricity'],impact=x['impact'],delta=delta)
        for k,ex in sorted(original.items()):
            cases[k]=dict(base=numeric(ex))
            if k in rebuild:
                trial=rebuild[k];old=ex['meters'];new=trial['meters']
                need(old.keys()==new.keys()and all(close(v,new[field])for field,v in old.items()if field not in ('plant_electricity','coolant')),'other meter change')
                q={v['key']:v['quantity']for v in trial['terms']};q0=act[inv[k]['result']]['quantities']
                diff={t:q.get(t,0.)-q0.get(t,0.)for t in set(q)|set(q0) if not close(q.get(t,0.),q0.get(t,0.))}
                need(set(diff)<={'storage','refrigerant_make','refrigerant_leak'},'extra operation')
                need('storage'in diff and close(diff['storage'],new['plant_electricity']-old['plant_electricity']),'missing switching capability')
                cases[k]['trial']=dict(**numeric(trial),flows=diff,amounts=trial['coefficients'],services=trial['services'])
    cols=[u+'@'+str(slot)for u in sorted(drivers)for slot in (0,2)]
    audit=dict(schema='storage-choices/1',run=name,source=sha(root/'seal.json'),software=seal['software']['signatures']['entire'],
               implementation=sha(__file__),states=counts,observations=obs,cases=cases,controls=cols,
               scanned=len(catalog),modeled=len(items),replayed=len(cases),changed=len(rebuild))
    save(dest,audit);print(name,counts,len(cases),len(rebuild),len(cols),flush=True)
if __name__=='__main__':run(sys.argv[1],sys.argv[2])
