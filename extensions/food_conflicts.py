"""Corporate reading bundles over recipe-linked, mixed and common-setting food grids."""
import sys,itertools,gzip,json,re,zipfile,io,csv
from collections import defaultdict
from pathlib import Path
import numpy as np
from conflict_sets import Incidence,need,union
from food_regimes import tables,value
from regimes import packed,sha
ROOT=Path(__file__).resolve().parents[1]

def assemble(block,key,enterprise,denom,bands):
    p=block['proof'];shape=p['shape']
    need(not p['aux'] and bands[0]['key']=='production'and shape['unit']=='t','unsupported boundary')
    basis=dict(key='production',group=None,low=shape['low'],high=shape['high'],normal=shape['scale'],column=0)
    raw={v['key']:v for v in p['bands']}
    meters=[dict(key=v['key'],group=v['key'],column=i,low=v['low'],high=v['high'],normal=v['normal'])
             for i,v in enumerate(bands[1:],1)]
    for v in meters:
        need(all(v[t]==raw[v['key']][t] for t in ('low','high','normal')),'reading drift')
    branch=enterprise.get('alternatives',{}).get(block.get('premise'))
    intervals=branch['windows'] if branch else denom['windows']
    need(max(t['bounds'][0]for t in intervals)==basis['low'] and
         min(t['bounds'][1]for t in intervals)==basis['high'],'denominator drift')
    source=[]
    for j,w in enumerate(intervals):
        loc=w['origin'].split('/')[-1]
        # A numerator used inside a derived window is not an independent fact.
        if loc in ('water','withdrawal'):
            b=raw.get('water')
            need(b is not None and b['unit']=='t' and b['low']==b['high']==w.get('numerator',w.get('amount'))
                  and set(w['refs'])==set(b['source']),'unresolved common water source')
            group='water'
        elif loc in ('ghg','operational'):
            need('ghg' not in raw and 'operational' not in raw,'unsupported emissions link')
            group='production_from_operating'
        elif loc=='qualified_output_t':
            group='reported_output'
        else:raise ValueError('unmapped origin '+loc)
        source.append(dict(key='window/'+str(j),group=group,low=w['bounds'][0],high=w['bounds'][1],
                     normal=basis['normal'],column=0,origin=w['origin'],references=w['refs']))
    return dict(fixed=[basis,*meters],linked=[*source,*meters])

def release_sets(archive,blocks,stress,inv):
    """Restore the original recipe-conditioned subset and each partial release.

    A common central operating level across products is a different test.
    """
    links=defaultdict(list);by=defaultdict(dict)
    for key,block in blocks.items():
        if key not in stress['organization']:continue
        p=block['proof']
        for case in p['matrix']['labels']:links[case].append((key,p['shape'],p['bands']))
    if not links:return {}
    grid=stress['grid'];offset=3+len(grid['axes'])
    with zipfile.ZipFile(archive) as z:
        for row in json.loads(z.read('index.json'))['rows']:
            feed=csv.reader(io.StringIO(z.read(row['path']).decode('utf-8-sig')))
            header=next(feed)
            need(header[offset-1]=='变动掩码','changed columns')
            meters=[(i,k,u)for i,(a,k,u)in enumerate(row['fields'],offset) if a=='表量']
            for record in feed:
                case=record[0]
                if case not in links:continue
                point=tuple(map(int,record[2:offset-1]));mask=int(record[offset-1])
                level=inv[case]['point'][grid['base_axis']]
                need(mask==sum(1<<i for i,x in enumerate(point) if grid['levels'][x]!=level),'recipe alignment')
                data={('表量',k):(float(record[i]),u)for i,k,u in meters if record[i]}
                for k,shape,met in links[case]:
                    scale=shape['scale'];amount=value(data,'表量',shape['driver'],shape['unit'])
                    coords=(scale,*(value(data,'表量',m['key'],m['unit'])/amount*scale for m in met))
                    by[k].setdefault(coords,set()).add(mask)
    return by

def indices(t,free,archive):
    t.compile()
    series={};poss=sorted(t.allpoints)
    need(set(poss)==set(itertools.product(range(len(t.levels)),repeat=len(t.axes))),'incomplete settings')
    for pt in poss:
        series['.'.join(map(str,pt))]=np.flatnonzero(t.lookup[pt])
    need(set(free)==set(t.values),'two physical streams disagree')
    for k,record in archive['subsets'].items():
        idx=[i for i,v in enumerate(t.values) if any((m&int(k))==m for m in free[v])]
        ids=sorted('c-'+sha(packed([t.values[j]]))[:20]for j in idx)
        need(len(idx)==record['unique'] and sha(packed(ids))==record['columns_sha256'],'candidate set commitment')
        label='mixed' if int(k)==(1<<len(t.axes))-1 else 'release-'+k
        series[label]=np.array(idx,dtype=int)
    return series

def audit(task,plan,old,free):
    sets=indices(task,free,old);main='release-0'
    result={};columns=np.array(task.values,dtype=float).T
    for mode,readings in plan.items():
        by_id={}
        for setting,idx in sets.items():
            names=[task.tags[j]for j in idx]
            domain=Incidence(readings,names,columns[:,idx])
            trial=domain.diagnose(ranges=mode=='fixed' and setting in (main,'mixed'))
            trial['domain']=sha(packed(names))
            by_id[setting]=trial
        firms=[v for k,v in by_id.items() if '.'in k]
        labels=firms[0]['groups']
        q=union(firms,len(labels))
        need(all(v['groups']==labels for v in by_id.values()),'different coordinates')
        for k,prior in old['subsets'].items():
            label='mixed' if int(k)==(1<<len(task.axes))-1 else 'release-'+k
            need(bool(by_id[label]['inconsistent'])!=prior['exact'],'disagrees with archived envelope')
        result[mode]=dict(domains=by_id,uniform=q,groups=labels)
    for label in sets:
        need(bool(result['fixed']['domains'][label]['inconsistent'])==bool(result['linked']['domains'][label]['inconsistent']),'different full premises')
    return dict(origin=main,sets=result,unique=len(task.values),observations=plan,
                original=task.total,coordinates=sha(packed(task.values)))

def execute(run,out):
    need(re.fullmatch('[a-z0-9-]+',run),'run')
    out=out.resolve()
    need(not any(ROOT/x in out.parents for x in ('runs','releases')),'immutable inputs')
    path=ROOT/'runs'/run
    seal=json.loads((path/'seal.json').read_bytes())
    def doc(k):
        k='docs/'+k+'.json';file=(path/'delivery'/k).read_bytes()
        need(sha(file)==seal['delivery'][k],k)
        return json.loads(file)
    tasks,meta,notes,stress=tables(path,ROOT/'validation/physical'/(run+'.zip'))
    enterprise=doc('enterprise');denom=doc('denominator')
    results={};layers=enterprise.get('blocks',{})
    free=release_sets(ROOT/'validation/physical'/(run+'.zip'),layers,stress,doc('inventory'))
    for k,d in stress['organization'].items():
        task=tasks['organization',k];block=layers[k]
        obs=assemble(block,k,enterprise,denom,task.bands)
        r=audit(task,obs,d,free[k])
        r['metadata']=meta['organization',k]
        r['units']={t['key']:t['unit'] for t in block['proof']['bands']}
        results[k]=r
        print(run,k,r['original'],r['unique'],{m: [u['domains'][r['origin']]['inconsistent'],
                      u['domains']['mixed']['inconsistent'],u['uniform']['inconsistent']]for m,u in r['sets'].items()},flush=True)
    need(set(results)=={k for k,d in layers.items() if 'proof'in d},'lost layer')
    data=dict(schema='joint-readings/2',run=run,meta=notes,status=enterprise['status'],
              limits=enterprise.get('reason'),studies=results,
              scripts={f:sha((ROOT/'extensions'/f).read_bytes())for f in
                       ('conflict_sets.py','food_conflicts.py','regimes.py','food_regimes.py')})
    buf=gzip.compress(packed(data),mtime=0)
    out.parent.mkdir(exist_ok=True,parents=True)
    if out.exists():need(out.read_bytes()==buf,'prior copy differs')
    else:
        with out.open('xb') as f:f.write(buf)
    print(run,len(buf),sha(buf),flush=True)

if __name__=='__main__':execute(sys.argv[1],Path(sys.argv[2]))
