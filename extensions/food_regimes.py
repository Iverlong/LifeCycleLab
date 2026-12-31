"""Adapter for the sealed physical archive of food and beverage activity grids.

Usage: python -B extensions/food_regimes.py <run> <physical zip> <result>
"""
from pathlib import Path
import csv,io,json,zipfile,gzip,sys,math,itertools
import scipy
from collections import defaultdict
from regimes import Regions,sha,packed,need

# These structural-zero definitions are the food adapter's ingredient contract.
# A missing site meter or a required reference channel always stops processing.
OPTIONAL={'tea','minor','sugar','coffee','rapeseed_oil','soy'}
ABSENT={'juice_received':{'tea'},'single_strength':{'tea'}}
UNITS={'kg':('mass',1.),'t':('mass',1000.),'L':('volume',1.),'m3':('volume',1000.),
       'kWh':('electric',3.6),'MWh':('electric',3600.)}

def value(data,typ,name,unit):
    v,u=data[typ,name]
    if u==unit:return v
    need(UNITS[u][0]==UNITS[unit][0],'unit mismatch')
    return v*UNITS[u][1]/UNITS[unit][1]

def measurement(data,route,key,unit):
    if key in OPTIONAL:
        return value(data,'投入',key,unit)if ('投入',key)in data else 0.
    if ('表量',key)not in data and route in ABSENT.get(key,()):return 0.
    return value(data,'表量',key,unit)

def tables(run,archive):
    raw=(run/'seal.json').read_bytes();seal=sha(raw);catalog=json.loads(raw)['delivery']
    def book(name):
        f='docs/'+name+'.json';d=(run/'delivery'/f).read_bytes()
        need(sha(d)==catalog[f],name+' changed')
        return json.loads(d)
    evidence=json.loads(archive.with_suffix('.json').read_bytes())
    need(seal==evidence['seal'] and evidence['archive_sha256']==sha(archive.read_bytes()),'physical binding')
    stress=book('stress');grid=stress['grid'];inv=book('inventory')
    panels=book('analogues')['controls'];co=book('enterprise')
    tasks={};meta={};links=defaultdict(list);reference=defaultdict(list)
    for layer in ['reference','organization']:
        for k,v in stress[layer].items():
            task=Regions(grid['axes'],grid['levels'],v['physical_rows']);tasks[layer,k]=task
            if layer=='reference':
                w=panels[k];target=w['proof']['target'];unit=w['unit']
                need([t['key']for t in task.bands]==['total',*sorted(target)],'reference row order')
                observations=[]
                for key,t in sorted(target.items()):
                    u,den=t['unit'].split('/')
                    need(den==unit,'reference basis')
                    observations.append((key,u))
                for route in w['design']['routes']:reference[route].append((task,unit,observations))
                meta[layer,k]=dict(title=w['design']['title'],family=w['design'].get('family'),scope=w['design'].get('conditions'),
                                  unit=unit,source=w['design']['source'],members=sorted(w['domain']))
            else:
                block=co['blocks'][k];m=block['proof'];shape=m['shape'];targets=m['bands']
                need(not m['aux']and [t['key']for t in task.bands]==['production',*[t['key'] for t in targets]],'site order')
                need(all(z['parts']==[{'meter':z['key']}]for z in targets),'indirect observation')
                for p in m['matrix']['labels']:links[p].append((task,shape,targets))
                ids=co.get('alternatives',{}).get(block.get('premise'),{}).get('descriptor',{}).get('source_windows',[])
                meta[layer,k]=dict(title=' / '.join([*ids,block.get('roster',k)]),suspended=block['suspended'],
                    missing=block['incompatible_by_absence'],unit=shape['unit'],members=sorted(block['members']))
    released=set();count=0
    with zipfile.ZipFile(archive) as z:
        index=json.loads(z.read('index.json'))
        need(index['binding']==seal and index['stream']==grid['stream_sha256']==evidence['raw_stream_sha256'] and
             grid['axes']==index['axes'] and index['levels']==grid['levels'] and not grid['excluded'],'mismatched stream')
        na=len(index['axes']);offset=3+na
        points=set(itertools.product(range(len(grid['levels'])),repeat=na))
        for row in index['rows']:
            records=csv.reader(io.StringIO(z.read(row['path']).decode('utf-8-sig'),newline=''))
            header=next(records)
            need(header[2:na+2]==grid['axes'] and header[offset:]==['|'.join(f)for f in row['fields']],'invalid header')
            cells={r['case']:r for r in row['models']}
            seen=defaultdict(set)
            for values in records:
                case,tpl=values[:2];phase=tuple(map(int,values[2:2+na]));line=inv[case];route=line['technology']['route']
                need(len(header)==len(values)and phase in points and phase not in seen[case] and
                     line['product']==row['pid']and cells[case]['template']==tpl,'unbound case')
                seen[case].add(phase);count+=1
                data={(g,k):(float(x),u) for (g,k,u),x in zip(row['fields'],values[offset:])
                      if g in ('表量','投入')and x!=''}
                for t,shape,target in links.get(case,[]):
                    basis=value(data,'表量',shape['driver'],shape['unit']);scale=shape['scale']
                    need(basis>0,'physical basis')
                    t.add(case,phase,[scale]+[value(data,'表量',v['key'],v['unit'])/basis*scale for v in target])
                for t,unit,fields in reference.get(route,[]):
                    basis=value(data,'表量','volume'if unit=='L'else'product',unit)
                    need(basis>0,'panel basis')
                    t.add(case,phase,[1.]+[measurement(data,route,k,u)/basis for k,u in fields])
            need(seen.keys()==cells.keys()and all(pts==points for pts in seen.values()) and
                 not set(cells).intersection(released),'grid coverage')
            released.update(cells)
    need(released==inv.keys() and count==grid['expected'],'incomplete stream')
    blank=[dict(key=k,title=r['design']['title'],status=r['status'])for k,r in panels.items()if not r.get('proof')]
    notes=dict(seal=seal,physical=evidence['archive_sha256'],axes=grid['axes'],levels=grid['levels'],
        original=count,unrepresented=blank,organization=co['status'],adapter=sha(Path(__file__).read_bytes()),
        engine=sha(Path(__file__).with_name('regimes.py').read_bytes()),scipy=scipy.__version__)
    return tasks,meta,notes,stress

def execute(run,archive,out):
    need(run.resolve()not in out.resolve().parents,'protect input')
    tasks,meta,result,old=tables(run,archive)
    for (kind,k),r in tasks.items():
        z=r.investigate();expanded=z['records'][z['full']]
        reference=old[kind][k]['subsets'][str(2**len(r.axes)-1)]
        need(abs(expanded['minimum']-reference['minimum'])<=5.e-8 and expanded['count']==reference['count'] and
             expanded['unique']==reference['unique'] and
             (expanded['state']=='compatible')==reference['exact'],('mixed control',k,expanded['unique'],reference['unique']))
        result.setdefault('systems',{}).setdefault(kind,{})[k]=dict(metadata=meta[kind,k],**z)
    buf=gzip.compress(packed(result),mtime=0)
    out.parent.mkdir(exist_ok=True,parents=True)
    if out.exists():need(out.read_bytes()==buf,'different output at destination')
    else:
        with out.open('xb')as f:f.write(buf)
    print(out.name,len(tasks),sum(len(d['records']) for t in result['systems'].values() for d in t.values()),
          len(buf),sha(buf))

if __name__=='__main__':
    if len(sys.argv)!=4:raise SystemExit('food_regimes.py <run> <physical zip> <result>')
    execute(*map(Path,sys.argv[1:]))
