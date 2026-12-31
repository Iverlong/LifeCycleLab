"""Joint energy interventions on factory storage. No scoring code and no company constants."""
import json,sys,itertools,math,collections,hashlib
from pathlib import Path
import numpy as np
from scipy.optimize import linprog
if __package__:
    from .storage_screen import BASE,pack,sha,need,read,load,save,close,archive
else:
    from storage_screen import BASE,pack,sha,need,read,load,save,close,archive

def classes(items,obs,mask):
    groups=collections.defaultdict(list)
    for k,m in sorted(items.items()):
        z=obs[k]
        room=z['suggested_class']if z['status']=='opposite' and z['signal']in mask else m['comparable']
        groups[room,m['equivalent_unit']].append(k)
    return {pair for g in groups.values() for pair in itertools.combinations(g,2)}

def choices(flags):
    tags=sorted({x['signal']for x in flags.values()if x['status']=='opposite'})
    return {'+'.join(z) or 'as_is':list(z)for i in range(len(tags)+1)for z in itertools.combinations(tags,i)}

def overlaps(items,obs,inv,activities,rules,fac,stored,scenarios,original):
    before={(z['left'],z['right']):z for z in original['pairs'].values()}
    sets={name:classes(items,obs,mask)for name,mask in scenarios.items()}
    need(sets['as_is']==set(before),'pair scope')
    refs={x['product']:k for k,x in inv.items()if x['reference']}
    need(set(refs)==set(items),'no unique base')
    views={};tests={};grid=sorted(fac)
    rates=np.array([fac[k]['values'] for k in grid])
    for k,id in refs.items():
        c=inv[id];v=collections.defaultdict(float)
        flows=rules['patterns'][rules['bindings'][c['program']][0]]['flows']
        for key,t in activities[c['result']]['quantities'].items():v[flows[key]['source']]+=t
        def normalize(d):return np.array([d.get(z,0.)/c['equivalent']for z in grid])
        views[k]=normalize(v)
        need(close(views[k]@rates[:,1],c['intensity']),'unit check')
        if 'trial'in stored.get(id,{}):
            alt=stored[id]['trial'];tests[k]=normalize(alt['amounts'])
            need(close(tests[k]@rates[:,1],alt['impact']/c['equivalent']),'trial estimate')
    def calc(u,v):
        a=u-v;lo=float(np.minimum(rates[:,0]*a,rates[:,2]*a).sum())
        hi=float(np.maximum(rates[:,0]*a,rates[:,2]*a).sum());center=float(a@rates[:,1])
        status='flip'if lo<-1.e-12 and hi>1.e-12 else 'below'if hi<-1.e-12 else 'above'if lo>1.e-12 else 'equal'if max(abs(lo),abs(hi))<=1.e-12 else 'touch'
        return [lo,center,hi,status]
    all_pairs=sorted(set.union(*sets.values()))
    def delta(a,b,m):
        vec=lambda v:tests[v] if v in tests and obs[v]['signal'] in m else views[v]
        return calc(vec(a),vec(b))
    rows=[]
    for a,b in all_pairs:
        results={tag:delta(a,b,m)for tag,m in scenarios.items()}
        if (a,b)in before:
            origin=before[a,b];ref=origin['common_factors'];z=results['as_is']
            need(close(z[0],ref['min']['value']) and close(z[1],origin['central']) and close(z[2],ref['max']['value'])and
                 ref['reversible']==(z[3]=='flip'),'reference contrast')
        rows.append(dict(left=a,right=b,domain=[t for t,pairs in sets.items()if (a,b)in pairs],supply=results))
    report={}
    for declared,allowed in sets.items():
        orig=sets['as_is']
        report[declared]=dict(retained=len(allowed&orig),lost=len(orig-allowed),gained=len(allowed-orig),
              cases={mode:collections.Counter(r['supply'][mode][3]for r in rows if declared in r['domain'])for mode in scenarios})
    return dict(scope=report,records=rows)

def lp(a,b,c):
    """Certify the numerical primal and dual. Never turn an unresolved solve into a zero."""
    for method,pre in [('highs-ds',True),('highs-ds',False),('highs-ipm',False)]:
        r=linprog(c,A_ub=a,b_ub=b,method=method,options=dict(presolve=pre,
                    primal_feasibility_tolerance=1e-9,dual_feasibility_tolerance=1e-9))
        if not r.success:continue
        x=np.maximum(0.,r.x);y=np.minimum(0.,r.ineqlin.marginals)
        value=float(c@x)
        worst=max(float(np.max(a@x-b)),float(np.max(y@a-c)),abs(float(b@y)-value),0.)
        if worst<=1.e-8:
            return dict(value=value,residual=worst,method=method,pre=pre,dual=y.tolist()),x
    raise ValueError('could not reproduce material bound')

def matrix_result(a,b,e,cols,sets,tol,old):
    need(a.shape==(len(b),len(cols))and len(cols)==len(set(cols)),'order')
    # Equal columns are interchangeable only within the given objective.
    comp,first,recode=np.unique(a.T,axis=0,return_index=True,return_inverse=True)
    recode=recode.reshape(-1);comp=comp.T
    need(np.array_equal(comp[:,recode],a),'compression')
    n=comp.shape[1]
    minimax,pt=lp(np.column_stack((comp,-e)),b,np.r_[np.zeros(n),1.])
    minimax['weights']={cols[first[j]]:float(pt[j]) for j in range(n) if pt[j]>0}
    radius=minimax['value']+tol
    need(tol>=0.,'corridor')
    def low(r):
        chosen={};tested=0
        if minimax['value']>r+1.e-9:return None
        for key,labels in sets.items():
            if labels.isdisjoint(minimax['weights']):continue
            mask=np.array([float(k in labels)for k in cols])
            tested+=1
            # For any fixed aggregate weight use the cheapest representative.
            # Find that representative separately for each group.
            cost=np.ones(n)
            np.minimum.at(cost,recode,mask)
            idx=first.copy()
            alt=np.flatnonzero(mask==0)
            idx[recode[alt]]=alt
            need(np.array_equal(mask[idx],cost),'objective changed by collapse')
            f,sol=lp(comp,b+e*r,cost)
            f['weights']={cols[idx[j]]:float(sol[j])for j in range(n)if sol[j]>0}
            chosen[key]=f
        return dict(radius=r,checks=tested,limits=chosen)
    current=low(radius);fixed=low(old)if abs(radius-old)>1.e-11 else 'same'
    return dict(minimum=minimax,own=current,kept=fixed,columns=n)

def groups(cols,inv,profiles,obs):
    seen=collections.defaultdict(list);g=collections.defaultdict(set)
    for k in cols:
        p=inv[k]['product'];g['item/'+p].add(k);g['route/'+profiles[p]['route']].add(k)
        seen[p].append([inv[k]['point'],inv[k]['result']])
    # The equivalence class is fixed on the original profiles to track loss of apparent substitutes.
    types={}
    for p,v in seen.items():
        code=hashlib.sha256(pack(sorted(v,key=pack))).hexdigest()
        types.setdefault(code,[]).append(p)
    for code,s in types.items():
        if len(s)<2:continue
        g['shared/'+code[:20]]=set.union(*(g['item/'+p]for p in s))
    return {k:v for k,v in sorted(g.items())if len(v)<len(cols)}

def enterprise(layer,proof,study,inv,activities,profiles,scenarios):
    m=proof['matrix'];cols=m['labels'];keys=m['rows']
    full=np.array(m['matrix'],float);b=np.array(m['rhs']);el=np.array(m['elastic'])
    bands={r['key']:r for r in proof['bands']};tag='plant_electricity'
    if tag not in bands:return dict(status='no_electric_meter')
    if not any('trial' in study['cases'][c] for c in cols):return dict(status='no_alternative_in_scope')
    need(bands[tag]['unit']=='MWh'and proof['shape']['unit']=='t'and proof['shape']['driver']=='product'and
         bands[tag]['parts']==[{'meter':tag}],'unsupported electricity normalisation')
    scale=proof['shape']['scale']/bands[tag]['normal']
    masses=np.array([activities[inv[k]['result']]['meters']['product'] for k in cols])
    energy_rows=[(keys.index(tag+side),sign)for side,sign in [('+',1.),('-',-1.)]if tag+side in keys]
    need(energy_rows and np.min(masses)>0,'scope')
    sets=groups(cols,inv,profiles,study['observations'])
    d=dict(status='tested',normal_mass=proof['shape']['scale'],extra=proof['additional_tolerance'],
           original=proof['radius'],trials={},members={k:sorted(v)for k,v in sets.items()})
    for tag,mask in scenarios.items():
        def current(k):
            x=study['cases'][k]
            z=study['observations'][inv[k]['product']]
            return x['trial']if 'trial'in x and z['signal']in mask else x['base']
        chosen=[current(k)for k in cols]
        for driver in ['as_is',*study['controls']]:
            power=np.array([u['power']+u['delta'].get(driver,(0.,))[0]for u in chosen])
            a=full.copy()
            for h,sign in energy_rows:a[h]=sign*scale*power/masses
            if driver==tag=='as_is':
                need(np.max(np.abs(full-a))<=2.e-10,'electric loading changed')
            trial=matrix_result(a,b,el,cols,sets,proof['additional_tolerance'],proof['radius'])
            if driver==tag=='as_is':
                need(close(trial['minimum']['value'],proof['exact']['repair']['value']),'original radius')
                for k,v in proof['descriptions'].items():
                    if len(v)!=1:continue
                    label,x=next(iter(v.items()));key={'product':'item','tag.route':'route'}.get(label)
                    if not key or key+'/'+x not in sets:continue
                    root=proof['corridor']or proof['exact']
                    bound=trial['own']['limits'].get(key+'/'+x,{}).get('value',0.)
                    need(abs(bound-root['scores'][k]['min_fraction'])<=1.e-7,'original lower bound')
            d['trials'][tag+'|'+driver]=trial
    # Hold a common tolerance *within each shared intervention*. The original
    # corridor may be much looser than either model under that intervention.
    for driver in ['as_is',*study['controls']]:
        cap=max(d['trials'][tag+'|'+driver]['own']['radius'] for tag in scenarios)
        for tag,mask in scenarios.items():
            trial=d['trials'][tag+'|'+driver]
            if cap-trial['own']['radius']<=1.e-11:
                trial['common']='same'
                continue
            selected=[]
            for k in cols:
                row=study['cases'][k];h=study['observations'][inv[k]['product']]
                part=row['trial'] if 'trial'in row and h['signal']in mask else row['base']
                selected.append(part['power']+part['delta'].get(driver,(0.,))[0])
            a=full.copy()
            for index,sign in energy_rows:a[index]=sign*scale*np.array(selected)/masses
            trial['common']=matrix_result(a,b,el,cols,sets,proof['additional_tolerance'],cap)['kept']
            need(isinstance(trial['common'],dict),'missing common tolerance')
    return d

def run(file,dest):
    s=load(file);root,seal,doc=archive(s['run'])
    need(s['source']==sha(root/'seal.json')and s['implementation']==sha(Path(__file__).with_name('storage_screen.py')),'wrong screen')
    inv=doc('inventory');act=doc('activities')
    obs=s['observations'];scenarios=choices(obs)
    pairs=overlaps(doc('items'),obs,inv,act,doc('rules'),doc('factors'),s['cases'],scenarios,doc('counterexamples'))
    systems={}
    if s['changed']:
        for k,block in doc('enterprise').get('blocks',{}).items():
            if block['status']!='projected':continue
            systems[k]=enterprise(k,block['proof'],s,inv,act,doc('profiles'),scenarios)
            print(s['run'],k,len(systems[k].get('trials',{})),flush=True)
    result=dict(schema='storage-accounts/1',run=s['run'],basis=sha(file),source=s['source'],implementation=sha(__file__),
                cases=scenarios,comparisons=pairs,systems=systems)
    save(dest,result)
    print(s['run'],len(pairs['records']),'pairs in union',len(systems),'systems')
if __name__=='__main__':run(Path(sys.argv[1]),Path(sys.argv[2]))
