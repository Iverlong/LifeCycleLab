"""Deterministic counterfactual decisions for one frozen LifeCycleLab delivery.

Read only the sealed numeric books. Replace one input at every consumer, then
rebuild service priorities, pair contrasts and links to physical projections.
External reviews, adapter-specific field names and source identities are not inputs.
"""
from collections import defaultdict
from pathlib import Path
from itertools import combinations
import hashlib,json,sys,gzip,math
import numpy as np

EPS=1.e-12
EDGES={'low':0,'high':2}
OPS={'+':np.add,'-':np.subtract,'*':np.multiply,'/':np.divide,
     '^':np.power,'min':np.minimum,'max':np.maximum}

def check(x,msg):
    if not x:raise ValueError(str(msg))
def sha(x):return hashlib.sha256(x).hexdigest()
def packed(z):
    return json.dumps(z,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode()
def close(a,b,msg):
    check(np.allclose(a,b,rtol=2.e-10,atol=2.e-11),(msg,str(a)[:120],str(b)[:120]))

def archive(run):
    root=run/'delivery'/'docs'
    raw=(run/'seal.json').read_bytes()
    sealed=json.loads(raw)
    def read(k):
        d=(root/(k+'.json')).read_bytes()
        check(sha(d)==sealed['delivery']['docs/'+k+'.json'],'changed sealed book '+k)
        return json.loads(d)
    return dict(seal=sha(raw),books={k:read(k) for k in (
        'rules','parameters','factors','inventory','activities','intervention','counterexamples',
        'responses','enterprise')})

def clamp_plan(par,fac,register):
    arms=[dict(id='',side='',label='control',value=None)]
    omitted=[]
    for name,record in sorted(register['experiments'].items()):
        role,key=record['role'],record['key']
        check(role in ('factor','parameter') and name==role+'/'+key,'invalid handle')
        row=(par if role=='parameter' else fac)[key]
        lo,mid,hi=row['values']
        check(-math.inf<lo<=mid<=hi<math.inf and lo<hi,'bad input bounds')
        for side,slot in EDGES.items():
            t=record['tests'][side]
            if not t['valid']:
                check(t['invalid'],'no exclusion proof')
                omitted.append(dict(id=name,side=side,invalid=t['invalid']))
                continue
            check(not t['invalid'],'invalid consumers')
            arms.append(dict(id=name,side=side,value=row['values'][slot],
                     key=key,role=role,label=row['label'],unit=row['unit'],calls=t['calls'],
                     prompt=row.get('prompt'),sources=row['sources']))
    return arms,omitted

def box_stack(factors,keys,arms):
    f=np.array([factors[k]['values'] for k in keys],float)
    check(np.isfinite(f).all() and (np.diff(f,axis=1)>=0).all() and (f>=0).all(),'invalid factor box')
    stack=np.tile(f[None,:,:],(len(arms),1,1))
    for a,z in enumerate(arms):
        if z.get('role')=='factor':stack[a,keys.index(z['key']),:]=z['value']
    return stack

def evaluate(rule,args,book,pins,n,old):
    """Vectorized independent execution with all declared physical guards."""
    values=[]
    with np.errstate(divide='raise',invalid='raise',over='raise'):
        for op,*q in rule['nodes']:
            if op=='num':v=np.full(n,q[0],float)
            elif op=='read':
                k,i=args[q[0]]
                v=np.full(n,book[k]['values'][i],float)
                for j,bound in pins.get(k,()):v[j]=bound
            else:
                l,r=q
                check(0<=l<len(values) and 0<=r<len(values) and op in OPS,'non-causal expression')
                v=OPS[op](values[l],values[r])
            values.append(v)
    val=np.array(values)
    check(np.isfinite(val).all(),'non-finite activity')
    for key,b in rule['limits'].items():
        v=val[b['node']]
        if b['low'] is not None:check(v.min()>=b['low']-1.e-11,'low '+key)
        if b['high'] is not None:check(v.max()<=b['high']+1.e-11,'high '+key)
    for key,b in rule['balances'].items():
        v,w=val[b['inlet']],val[b['outlet']]
        check(v.min()>=-1.e-11 and w.min()>=-1.e-11 and
              np.all(abs(v-w)<=np.maximum(1.e-11,1.e-10*np.maximum(abs(v),abs(w)))),'unbalanced '+key)
        check(np.max(abs(np.array([v[0],w[0]])-old['balances'][key]))<=2.e-10,'old balance '+key)
    for key,b in rule['meters'].items():
        v=val[b['node']]
        check(b['signed'] or v.min()>=-1.e-11,'negative meter '+key)
        check(math.isclose(v[0],old['meters'][key],rel_tol=2.e-10,abs_tol=2.e-11),'old meter '+key)
    flows={}
    for key,b in rule['flows'].items():
        v=val[b['quantity']]
        check(v.min()>=-1.e-11,'negative flow '+key)
        v=np.where(v>1.e-15,v,0.)
        check(math.isclose(v[0],old['quantities'].get(key,0.),rel_tol=2.e-10,abs_tol=2.e-11),'old flow '+key)
        flows[key]=v
    check(set(old['quantities'])=={k for k,a in flows.items() if a[0]>0},'flow coverage')
    return flows

def regret(amount,box):
    """amount is [arm, case, service, factor]. Shared coefficients must cancel.

    max[(j-i) f] = j U - i L - sum_f min(i_f,j_f)(U_f-L_f).
    Work one overlap factor at a time. A self comparison is exactly zero.
    """
    lo,mid,hi=np.moveaxis(box,-1,0)
    check(amount.ndim==4 and amount.shape[0]==len(box) and amount.shape[-1]==box.shape[1]
          and np.min(amount)>=0 and np.min(np.diff(box,axis=-1))>=0,'invalid service domain')
    apply=lambda a:np.einsum('acsf,af->acs',amount,a)
    gap=apply(hi)[:,:,None,:]-apply(lo)[:,:,:,None]
    shared=(amount>0).any(axis=(0,1)).sum(axis=0)>1
    for f in np.where(shared)[0]:
        v=amount[:,:,:,f]
        gap-=np.minimum(v[:,:,:,None],v[:,:,None,:])*(hi[:,f]-lo[:,f])[:,None,None,None]
    d=np.arange(amount.shape[2]);gap[:,:,d,d]=0.
    enabled=(amount>0).any(axis=(1,3))
    check(enabled.any(axis=1).all(),'empty service set')
    # Inactive services cannot be recommended. A zero term never raises regret.
    worst=np.where(enabled,gap.max(axis=(1,3)),np.inf)
    return apply(mid),worst,gap

def gap_witness(k,a,amount,box,gap,cases,services,fkeys):
    m,j=np.unravel_index(gap[a,:,k,:].argmax(),gap[a,:,k,:].shape)
    first,second=amount[a,m,k],amount[a,m,j]
    d=second-first
    z=np.where(d>0,box[a,:,2],np.where(d<0,box[a,:,0],box[a,:,1]))
    x=float(z@first);y=float(z@second)
    close(y-x,gap[a,m,k,j],'gap witness')
    return dict(case=cases[m],chosen=services[k],against=services[j],gap=float(gap[a,m,k,j]),
        impacts=[x,y],point={n:float(u)for n,u,v in zip(fkeys,z,d)if v})

def classify(lo,hi):
    return np.select([(lo< -EPS)&(hi>EPS),hi< -EPS,lo>EPS,(lo>=-EPS)&(hi<=EPS),hi<=EPS],
                     ['both','left','right','tie','left_or_tie'],default='right_or_tie')

def contrasts(x,y,box,ij,chunk=48):
    """Exact endpoints over given admissible case pairs and shared factor box."""
    check(len(ij)>0 and chunk>=1,'empty comparison set')
    ii,jj=np.asarray(ij,dtype=int).T
    lo=np.empty(len(box));hi=lo.copy()
    il=np.zeros(len(box),int);ih=il.copy()
    for start in range(0,len(box),chunk):
        cut=slice(start,start+chunk)
        d=x[cut][:,ii]-y[cut][:,jj]
        mid=np.einsum('acf,af->ac',d,(box[cut,:,0]+box[cut,:,2])*.5)
        radius=np.einsum('acf,af->ac',abs(d),(box[cut,:,2]-box[cut,:,0])*.5)
        small=mid-radius;large=mid+radius
        lo[cut]=small.min(axis=1);hi[cut]=large.max(axis=1)
        il[cut]=small.argmin(axis=1);ih[cut]=large.argmax(axis=1)
    return lo,hi,classify(lo,hi),ii[il],jj[il],ii[ih],jj[ih]

def proof_pair(left,right,x,y,a,box,keys,t):
    result={}
    for name,m,n,sign,limit in (('lo',t[3][a],t[4][a],1,t[0][a]),('hi',t[5][a],t[6][a],-1,t[1][a])):
        d=x[a,m]-y[a,n]
        z=np.where(sign*d>0,box[a,:,0],np.where(sign*d<0,box[a,:,2],box[a,:,1]))
        impacts=[float(z@x[a,m]),float(z@y[a,n])]
        close(impacts[0]-impacts[1],limit,'pair extrema')
        result[name]=dict(cases=[left[m],right[n]],impacts=impacts,
              point={k:float(u)for k,u,v in zip(keys,z,d) if v})
    return result

def support(arms,enterprise,response):
    """Read each sealed physical decision for the same endpoint.

    Compare lower bounds on both the old corridor and the new near-feasible
    corridor. Never equate an infeasible prior corridor with zero production.
    """
    out={}
    for name,g in sorted(response['scopes'].items()):
        model=enterprise['blocks'][name]['proof']
        effect=g['effect'];org=effect['original_positive']
        members=sorted(model['exposure'])
        check(len(members)==g['members'] and set(org)<=set(members),'scope mismatch')
        close(model['exact']['repair']['value'],effect['nominal'],'relaxation')
        check(model['compatible']==model['exact']['original']['feasible'],'baseline verdict')
        prior=model['radius'];base=dict(strict=model['compatible'],minimum=effect['nominal'],radius=prior,positive=org)
        states=[];proofs={}
        for i,z in enumerate(arms[1:],1):
            t=g['endpoints'][z['id']][z['side']]
            status=t['status']
            if status=='solved':
                key=t['case'];r=g['solves'][key]
                if key not in proofs:
                    new=r['near'];old=r['prior']
                    if 'same_as' in old:
                        check(old['same_as']=='near' and r['radius']==prior,'unbound prior')
                        old=new
                    check(new['possible'] and set(new['positive'])<=set(members),'invalid projection')
                    if old['possible']:check(set(old['positive'])<=set(members),'invalid prior')
                    proofs[key]=dict(strict=r['strict'],minimum=r['repair']['value'],radius=r['radius'],
                        prior=old['positive'] if old['possible'] else None,near=new['positive'])
            else:check(status in ('unchanged','no_path','invalid_driver'),'unsupported physical state')
            states.append(dict(index=i,status=status,proof=t.get('case')))
        info=enterprise['blocks'][name]
        out[name]=dict(control=base,unit=model['shape']['unit'],members=members,scale=model['shape']['scale'],
                       excluded=info.get('suspended',[]),absence=info.get('incompatible_by_absence'),
                       premise=info.get('premise'),roster=info.get('roster',name),
                       responses=states,proofs=proofs)
    return dict(status=response['status'],reason=response.get('reason'),systems=out)

class Study:
    def __init__(self,source):
        self.sha=source['seal'];b=source['books']
        self.raw=b;self.rules=b['rules'];self.original=b['counterexamples']
        self.inventory=b['inventory'];self.par=b['parameters']
        self.arms,self.exclusions=clamp_plan(self.par,b['factors'],b['intervention'])
        self.keys=sorted(b['factors']);self.cols={v:i for i,v in enumerate(self.keys)}
        self.box=box_stack(b['factors'],self.keys,self.arms)
        self.n=len(self.arms);self.highest=np.zeros(self.n);self.matches=np.zeros(self.n,int)
        self.pins=defaultdict(list);self.tables={};self.cache={};self.groups=defaultdict(list)
        for i,a in enumerate(self.arms):
            if a.get('role')=='parameter':self.pins[a['key']].append((i,a['value']))
        for m,row in sorted(self.inventory.items()):self.groups[row['product']].append(m)
        self.support=support(self.arms,b['enterprise'],b['responses'])
        check(self.groups.keys()==self.original['products'].keys(),'incomplete model coverage')
        check(self.original['products'].keys()==set(sum(self.original['sets'],[])),'incomplete comparison sets')
        self.meta=defaultdict(dict)

    def item(self,pid):
        cases=sorted(self.groups[pid],key=lambda m:(packed(self.inventory[m]['point']),m))
        rows=[self.inventory[k]for k in cases]
        ref,=[i for i,r in enumerate(rows)if r['reference']]
        check(len({(x['equivalent'],x['equivalent_unit'])for x in rows})==1 and rows[0]['equivalent']>0,'basis')
        what=[self.rules['bindings'][x['program']]for x in rows]
        programs=[self.rules['patterns'][name] for name,args in what]
        services=sorted({k['service']for t in programs for k in t['flows'].values()})
        amount=np.zeros((self.n,len(rows),len(services),len(self.box[0])))
        for c,(p,(_,args),r) in enumerate(zip(programs,what,rows)):
            obs=self.raw['activities'][r['result']]
            results=evaluate(p,args,self.par,self.pins,self.n,obs)
            for k,f in p['flows'].items():
                amount[:,c,services.index(f['service']),self.cols[f['source']]]+=results[k]/r['equivalent']
        middle,worst,gap=regret(amount,self.box)
        center=middle.sum(axis=2)
        close(center[0],[k['intensity'] for k in rows],'score baseline')
        check(np.all(np.isfinite(center)),'nonfinite totals')
        self.highest=np.maximum(self.highest,abs(center-center[0]).max(axis=1))
        for a,z in enumerate(self.arms[1:],1):
            t=self.raw['intervention']['experiments'][z['id']]['tests'][z['side']]
            m=t['witness']['case']
            if m in cases:
                ix=cases.index(m)
                close(center[a,ix]*rows[ix]['equivalent'],t['witness']['to_impact'],'intervention witness')
                self.matches[a]+=1
        active=(amount>0).any(axis=-1)
        check(active.any(axis=-1).all(),'empty model after clamping')
        leaders=np.where(active,middle,-np.inf).argmax(axis=2)
        choose=worst.argmin(axis=1);chief=leaders[:,ref]
        all_gaps=gap[np.arange(self.n),:,chief,:].copy()
        all_gaps[np.arange(self.n),:,chief]=-np.inf
        # Do not treat an unprovided service as competition with an active service.
        all_gaps[~active]=-np.inf
        robust=((leaders==chief[:,None]).all(axis=1))&(all_gaps.max(axis=(1,2)) < -EPS)
        base=self.original['products'][pid]
        check(set(base['services'])=={s for j,s in enumerate(services)if np.isfinite(worst[0,j])},'services')
        check(base['minimax']==services[choose[0]] and base['reference']==services[chief[0]]
              and bool(robust[0])==base['stable'],('base decisions',pid))
        for k,item in base['choices'].items():close(worst[0,services.index(k)],item['gap'],'worst gaps')
        indices=np.arange(self.n)
        moved=np.flatnonzero((chief!=chief[0])|(choose!=choose[0])|(robust!=robust[0]))
        cert={}
        for a in moved:
            opt=sorted({int(choose[0]),int(choose[a])})
            w=[gap_witness(k,a,amount,self.box,gap,cases,services,self.keys) for k in opt if np.isfinite(worst[a,k])]
            cert[str(a)]=dict(witnesses=w,reference={s:float(v) for s,v in zip(services,middle[a,ref]) if v>0})
        coeff=amount.sum(axis=2)
        points=[packed(r['point'])for r in rows]
        group=sha(packed([ref,[x.decode()for x in points]])+np.asarray(coeff,dtype='<f8').tobytes())
        if group not in self.tables:self.tables[group]=coeff
        self.meta[pid]=dict(group=group,ref=ref,cases=cases,points=points)
        return dict(unit=rows[0]['equivalent_unit'],reference=cases[ref],models=len(rows),formula_group=group,
            services=services,leaders=chief.tolist(),recommendations=choose.tolist(),stable=robust.tolist(),
            center=center[:,ref].tolist(),peak=middle[indices,ref,chief].tolist(),
            regret=worst[indices,choose].tolist(),change=cert)

    def pair(self,q):
        a,b=self.meta[q['left']],self.meta[q['right']]
        key=(a['group'],b['group'])
        x,y=(self.tables[k] for k in key)
        if key not in self.cache:
            pairs=[(i,j)for i in range(x.shape[1])for j in range(y.shape[1])]
            equal=[(i,j)for i,j in pairs if a['points'][i]==b['points'][j]]
            groups={'common_factors':[(a['ref'],b['ref'])],'same_switches':equal,'independent':pairs}
            valid=np.where((x!=0).any(axis=(0,1))|(y!=0).any(axis=(0,1)))[0]
            self.cache[key]=dict(tables={k:contrasts(x[:,:,valid],y[:,:,valid],self.box[:,valid],v)if v else None
                       for k,v in groups.items()},counts={k:len(v)for k,v in groups.items()},
                       center=((x[:,a['ref']]-y[:,b['ref']])*self.box[:,:,1]).sum(axis=1))
        z=self.cache[key];center=z['center']
        out=dict(left=q['left'],right=q['right'],unit=q['unit'],central=center.tolist(),domains={})
        close(center[0],q['central'],'central')
        check(z['counts']['independent']==q['cartesian_points'] and z['counts']['same_switches']==q['same_points'],
              'pair count')
        for name,t in z['tables'].items():
            if t is None:
                check(q[name] is None,'missing domain')
                out['domains'][name]=None;continue
            lo,hi,states,*_=t
            close([lo[0],hi[0]],[q[name]['min']['value'],q[name]['max']['value']],'endpoint')
            check((states[0]=='both')==q[name]['reversible'] and
                  (states[0] if states[0] in ('left','right') else None)==q[name]['strict'],'pair baseline')
            proof={}
            for idx in np.flatnonzero(states!=states[0]):
                proof[str(idx)]=proof_pair(a['cases'],b['cases'],x,y,idx,self.box,self.keys,t)
            out['domains'][name]=dict(points=z['counts'][name],lo=lo.tolist(),hi=hi.tolist(),
                                      status=states.tolist(),change=proof)
        return out

    def run(self):
        products={k:self.item(k) for k in sorted(self.groups)}
        for i,a in enumerate(self.arms[1:],1):
            t=self.raw['intervention']['experiments'][a['id']]['tests'][a['side']]
            close(self.highest[i],t['effect_abs'],'largest change')
            check(self.matches[i]==1,'missing intervention')
        original=self.original['pairs']
        check(sorted((q['left'],q['right'])for q in original.values())==
              sorted(v for g in self.original['sets']for v in combinations(g,2)),'incomplete pairs')
        pairs={k:self.pair(q) for k,q in sorted(original.items())}
        return dict(schema='linked-decisions/1',seal=self.sha,program=sha(Path(__file__).read_bytes()),
            environment=dict(python=sys.version.split()[0],numpy=np.__version__),
            interventions=self.arms,rejected=self.exclusions,products=products,pairs=pairs,enterprise=self.support,
            coverage=dict(items=len(products),models=len(self.inventory),pairs=len(pairs),arms=self.n-1,
                 triggered=sum(t['calls']for t in self.arms[1:]),physical_systems=len(self.support['systems']),
                 product_shapes=len(self.tables),pair_shapes=len(self.cache),
                 evaluated=len(self.inventory)*(self.n-1),points=sum(q['cartesian_points'] for q in original.values())))
def export(run,out):
    run=run.resolve();out=out.resolve()
    check(run not in out.parents and run!=out,'output must be outside archive')
    res=Study(archive(run)).run()
    data=gzip.compress(packed(res),compresslevel=6,mtime=0)
    out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists():check(out.read_bytes()==data,'refuse to replace different result')
    else:
        with out.open('xb')as f:f.write(data)
    print(res['coverage'],out.name,len(data),sha(data))

if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('linked_effects.py <sealed run> <output.json.gz>')
    export(*map(Path,sys.argv[1:]))
