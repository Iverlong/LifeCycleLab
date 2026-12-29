"""Recheck a sealed food delivery using only its data, Python and NumPy.

No production/assessment import. Uses midpoint / half-range for the pair envelope,
a separate expression reader and algebraic certificates instead of invoking the optimizer.
Scope is numerical integrity of the registered design, not an attestation of input accuracy.
"""
import collections, hashlib, itertools, json, math, operator, os, sys
from pathlib import Path
for var in ('OMP_NUM_THREADS','OPENBLAS_NUM_THREADS','MKL_NUM_THREADS'):
    os.environ[var]='1'
import numpy as np

HOME=Path(__file__).resolve().parents[1]
def load(file):return json.loads(Path(file).read_bytes())
def must(condition,msg):
    if not condition:raise ValueError(msg)
def close(x,y,name='disagreement',tol=1.e-9):
    must(math.isclose(x,y,rel_tol=tol,abs_tol=tol),name+' '+str((x,y)))
def key(kind,*parts):
    blob=json.dumps(parts,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
    return kind+'-'+hashlib.sha256(blob).hexdigest()[:20]
def match(x,y):
    must(set(x)==set(y),'nonmatching fields')
    for k in x:close(x[k],y[k],k)
def read_program(p,bindings,params,override=None):
    values=[]
    options={'+':operator.add,'*':operator.mul,'/':operator.truediv,'-':operator.sub,'min':min,'max':max,'^':pow}
    for opcode,i,*extra in p['nodes']:
        if opcode=='read':
            u,slot=bindings[i];value=(override[u] if override and u in override else params[u]['values'][slot])
        elif opcode=='num':value=i
        else:
            j,=extra
            must(0<=i<len(values)and 0<=j<len(values),'invalid formula order')
            value=options[opcode](values[i],values[j])
        must(math.isfinite(value),'nonfinite activity')
        values.append(value)
    for field,t in p['limits'].items():
        x=values[t['node']]
        must((t['low']is None or t['low']<=x) and (t['high']is None or t['high']>=x),'limit '+field)
    for t in p['balances'].values():close(values[t['inlet']],values[t['outlet']])
    return values


class Audit:
    def __init__(self,dest):
        self.path=dest
        self.manifest=load(dest/'manifest.json')
        def doc(k):return load(dest/('docs/'+k+'.json'))
        self.doc=doc
        self.inv=doc('inventory')
        self.items=doc('items')
        self.ledger=doc('denominator')
        self.activity=doc('activities')
        self.ft=doc('factors')
        self.stats={}
        self.labels={};self.layers={};self.views={};self.signatures={}
        self.by_prod=collections.defaultdict(list);self.baseline={};self.own={}
        self.nproof=0;self.errors=[]

    def integrity(self):
        m=self.manifest
        cases={v['case']:v for v in m['models']}
        must(len(cases)==len(m['models'])and set(cases)==set(self.inv),'manifest')
        missing=set(self.doc('catalog'))-set(self.items)
        cards=self.doc('cards')
        must({k for k,v in cards.items()if v['status']=='unresolved'}==missing,'gap register')
        must(set(cards)==set(self.doc('catalog')),'card coverage')
        must({v['id']for v in m['products']}==set(self.items),'missing product')
        expected=set();omitted=set()
        for k,group in self.doc('coverage').items():
            for name,scope in group['subsets'].items():
                cells=scope['axes'];active={x['id']for x in scope['excluded']}
                must(all(isinstance(x['reason'],str)and x['reason'].strip()for x in scope['excluded']),'unexplained missing case')
                grid={key('m',k,dict(zip([u['key']for u in cells],v)))for v in itertools.product(*(u['levels']for u in cells))}
                must(set(scope['cases'])==grid-active and active<=grid and not grid&expected,'missing cartesian cell')
                omitted.update(active);expected.update(grid)
        must(set(cases)==expected-omitted,'scenario set')
        self.stats.update(items=len(self.items),models=len(cases),excluded=len(omitted),unsupported=len(missing))
        rules=self.doc('rules');params=self.doc('parameters');sources=self.doc('sources')
        for entry in list(params.values())+list(self.ft.values()):
            must(set(entry['sources'])<=set(sources)and entry['sources'],'detached source')
        data={};links=0;balance_checks=0;worst=0
        ports=self.doc('ports')
        for i,v in self.inv.items():
            sku=v['product'];record=cases[i];self.by_prod[sku].append(i)
            must(sku==record['product']and v['reference']==(record['role']=='baseline'),'role')
            must(key('m',sku,v['point'])==i,'scenario identity')
            if v['reference']:
                must(sku not in self.baseline,'two references')
                self.baseline[sku]=i
            item=self.items[sku]
            self.labels[i]=dict(product=sku,group=item['group'])
            self.labels[i].update({'tag.'+k:y for k,y in {**item['labels'],**v['technology']}.items()})
            self.labels[i].update({'switch.'+k:y for k,y in v['point'].items()})
            rule,bind=rules['bindings'][v['program']]
            p=rules['patterns'][rule];x=read_program(p,bind,params)
            observed=self.activity[v['result']]
            qty={k:x[z['quantity']]for k,z in p['flows'].items()}
            must(min(qty.values())>=-1.e-10,'negative activity')
            qty={k:y for k,y in qty.items()if y>1.e-15}
            match(qty,observed['quantities']);links+=len(qty)
            levels={k:x[z['node']]for k,z in p['meters'].items()}
            match(levels,observed['meters'])
            self.layers[i]={k:(y,p['meters'][k]['unit'])for k,y in levels.items()}
            for k,z in p['balances'].items():
                for t,which in enumerate(('inlet','outlet')):
                    close(observed['balances'][k][t],x[z[which]])
                balance_checks+=1
            sums=collections.defaultdict(float);service=collections.defaultdict(float)
            for k,n in qty.items():
                part=p['flows'][k];u=part['source']
                service[part['service']]+=n*self.ft[u]['values'][1]
                sums[u]+=n
            match(service,observed['services'])
            calc=math.fsum(service.values())
            close(calc,v['impact']);close(calc/v['equivalent'],v['intensity'])
            must(record['directory']=='models/'+i,'directory alias')
            base=self.path/'models'/i
            axis,=load(base/'calc_lcia.json')['items']
            close(calc,axis['amount']);close(calc,ports[i]['native'])
            close(load(base/'values.json')[axis['id']]['amount'],axis['amount'])
            worst=max(worst,abs(calc-axis['amount']))
            self.views[i]={u:n/v['equivalent']for u,n in sums.items()}
            self.own[i]=set(sums)
        must(set(self.baseline)==set(self.items),'missing baseline')
        self.stats.update(links=links,balances=balance_checks,worst=worst)

    def pairs(self):
        study=self.doc('counterexamples');keys=sorted(self.ft)
        spans=np.array([self.ft[k]['values']for k in keys])
        mid=(spans[:,0]+spans[:,2])/2;half=(spans[:,2]-spans[:,0])/2
        groups=collections.defaultdict(list)
        for k,v in self.items.items():groups[v['comparable'],v['equivalent_unit']].append(k)
        wanted=set(pair for g in groups.values()for pair in itertools.combinations(sorted(g),2))
        got={(p['left'],p['right'])for p in study['pairs'].values()}
        must(wanted==got and len(got)==len(study['pairs']),'comparison coverage')
        mat={k:np.array([[self.views[t].get(u,0.)for u in keys]for t in ids])for k,ids in self.by_prod.items()}
        tot=sync=0;double=collections.Counter()
        for p in study['pairs'].values():
            a,b=p['left'],p['right'];left=self.by_prod[a];right=self.by_prod[b]
            delta=mat[a][:,None,:]-mat[b][None,:,:]
            same=np.array([[self.inv[t]['point']==self.inv[s]['point']for s in right]for t in left])
            center=delta@mid;radius=abs(delta)@half
            l=left.index(self.baseline[a]);r=right.index(self.baseline[b])
            close(p['central'],delta[l,r]@spans[:,1])
            must(p['cartesian_points']==same.size and p['same_points']==same.sum(),'point counts')
            tot+=same.size;sync+=int(same.sum())
            for k,pos in [('common_factors',(l,r)),('same_switches',same),('independent',np.s_[:,:])]:
                low=(center-radius)[pos];high=(center+radius)[pos]
                if low.size==0:
                    must(p[k]is None,'spurious contrast');continue
                mini,maxi=low.min(),high.max()
                must(p[k]['reversible']==(mini< -1.e-12 and maxi>1.e-12),'flip')
                if p[k]['reversible']:double[k]+=1
                for direction,amount in [('min',mini),('max',maxi)]:
                    witness=p[k][direction]
                    close(amount,witness['value'])
                    t=left.index(witness['left']);s=right.index(witness['right'])
                    must(k!='same_switches'or same[t,s],'unmatched witness')
                    must(k!='common_factors'or (t,s)==(l,r),'wrong baseline')
                    vector=np.array([witness['point'].get(z,v)for z,v in zip(keys,spans[:,1])])
                    must(np.all((vector>=spans[:,0])&(vector<=spans[:,2])),'out-of-range factor')
                    close(mat[a][t]@vector,witness['impacts'][0])
                    close(mat[b][s]@vector,witness['impacts'][1])
                    close(delta[t,s]@vector,amount)
        self.stats.update(pairs=len(wanted),cartesian=tot,synchronous=sync,flips=dict(double))


    def system(self,proof,layer,branch=None):
        windows=self.ledger['windows']
        observations=self.ledger['measurements']
        if branch is not None:
            account=self.ledger['linked']['scopes'][branch['descriptor']['parent']]
            windows=branch['windows'];observations=account['observations']
            must(windows and all(v in account['windows'] for v in windows),'orphaned premise')
            must(account['status']=='eligible' and account['windows']==windows or
                 account['status']=='conflict' and len(windows)==1,'ambiguous premise')
        for v in windows:
            if 'resolution'in v:
                da,db=v['resolution']
                for i,sign in enumerate((-1.,1.)):
                    close(v['bounds'][i],(v['amount']+sign*da/2)*v['factor']/(v['rate']-sign*db/2),'window')
            if 'numerator'in v and 'display_step'in v and not v.get('multiplier'):
                half=v['display_step']/2
                if v['rate']>half:
                    for i,op in enumerate((1,-1)):close(v['bounds'][i],v['numerator']/(v['rate']+op*half),'denominator')
        shape=proof['shape'];raw=proof['matrix'];cols=raw['labels'];scale=shape['scale']
        must(shape['unit']=='t'and shape['driver']=='product','not food mass projection')
        want={i for i in self.inv if (layer=='supplemented' or self.inv[i]['point']['evidence']=='catalog')and
              (layer!='dated'or self.items[self.inv[i]['product']]['labels']['scope']=='dated')}
        must(set(cols)==want and len(want)==len(cols),'scope mismatch')
        keys=[];matrix=[];right=[];elastic=[]
        def pair(k,vector,a,b,normal,flex):
            keys.extend([k+'-',k+'+'])
            right.extend([-a/normal,b/normal]);elastic.extend([flex/normal]*2)
            matrix.extend([-vector/normal,vector/normal])
        pair('production',np.full(len(cols),scale),shape['low'],shape['high'],scale,0.)
        close(shape['low'],max(q['bounds'][0]for q in windows))
        close(shape['high'],min(q['bounds'][1]for q in windows))
        size={'mg':1.e-9,'g':1.e-6,'kg':.001,'t':1.,'kWh':.001,'MWh':1.,'GJ':1.,'MJ':.001,
              'L':.001,'m3':1.}
        def meter(i,q):
            level,u=self.layers[i][q['meter']]
            driver,den=self.layers[i]['product']
            return level*size[u]/size[q['unit']]*scale/(driver*size[den])
        for band in proof['bands']:
            name=band['key'];obs,=[x for x in observations if x['meter']==name]
            values=np.array([meter(i,obs) for i in cols])
            lo=obs.get('low',obs['amount']);hi=obs.get('high',obs['amount'])
            close(lo,band['low']);close(hi,band['high'])
            pair(name,values,lo,hi,max(1.,obs['amount']),obs['amount'])
        a=np.array(matrix);b=np.array(right);e=np.array(elastic)
        must(keys==raw['rows'] and np.allclose(a,raw['matrix'],rtol=2.e-12,atol=2.e-12)
             and np.allclose(b,raw['rhs'],atol=1.e-12) and np.allclose(e,raw['elastic'],atol=1.e-12),'matrix regeneration')
        return (a,b,e,keys,cols)

    def certify(self,system,solution,*,cap=None,elastic=False,objective=None):
        a,b,e,keys,cols=system
        if cap is not None:
            a=np.vstack((a,cap));b=np.r_[b,0.];e=np.r_[e,0.];keys=keys+['~off']
        if elastic:
            a=np.column_stack((a,-e));cols=cols+['~slack']
            objective=np.r_[np.zeros(len(cols)-1),1.]
        if objective is None:objective=np.zeros(len(cols))
        def expand(k,v):
            must(set(v)<=set(k),'unrecognized support')
            return np.array([v.get(t,0.)for t in k])
        y=expand(keys,solution['dual'])
        error=[0.,float(max(y))]
        if solution['feasible']:
            x=expand(cols,solution['solution'])
            error.extend((-min(x),max(a@x-b),max(y@a-objective),abs(b@y-objective@x),
                          abs(solution['value']-objective@x)))
        else:
            error.extend((max(y@a),1.-b@y))
        worst=float(max(error))
        must(worst<1.e-7,'invalid bound or infeasibility certificate '+str(worst))
        self.errors.append(worst);self.nproof+=1

    def response(self,scope,source,org,archive=None):
        """Recompute normalized meter columns with an interpreter independent of the producer."""
        a,b,e,keys,cols=source
        replay=archive if archive is not None else self.doc('responses')
        doc=replay['scopes'][scope]
        inputs=self.doc('intervention')['experiments'];params=self.doc('parameters')
        f=self.doc('rules');scale=org['shape']['scale']
        must(set(doc['endpoints'])==set(inputs),'missing parameter test')
        programs=collections.defaultdict(list);owners=collections.defaultdict(list)
        for j,i in enumerate(cols):
            programs[self.inv[i]['program']].append(j)
            owners[self.inv[i]['product']].append(j)
        use=collections.defaultdict(set)
        for p in programs:
            for u,slot in f['bindings'][p][1]:use[u].add(p)
        units={'mg':1.e-9,'g':1.e-6,'kg':.001,'t':1.,'kWh':.001,'MWh':1.,'GJ':1.,'MJ':.001,'L':.001,'m3':1.}
        def recalculated(handle,endpoint):
            change=inputs[handle];tab=a.copy()
            if change['role']!='parameter':return tab
            k=change['key']
            for p in use[k]:
                loc,binding=f['bindings'][p]
                spec=f['patterns'][loc]
                x=read_program(spec,binding,params,{k:params[k]['values'][0 if endpoint=='low' else 2]})
                def get(key):
                    m=spec['meters'][key]
                    return x[m['node']]*units[m['unit']]
                size=get(org['shape']['driver'])
                must(size>0.,'invalid trial denominator')
                for band in org['bands']:
                    name=band['key']
                    val=get(name)*scale/(size*units[band['unit']]*band['normal'])
                    for sign,prefix in [(-1.,'-'),(1.,'+')]:
                        row=keys.index(name+prefix)
                        tab[row,programs[p]]=sign*val
            return tab
        checked=set();statuses=collections.Counter();floors=0
        def minima(trial,delta,t):
            nonlocal floors
            region=(trial,b+delta*e,e,keys,cols)
            self.certify(region,t['whole'])
            must(t['whole']['feasible']==t['possible'],'trial feasibility')
            if not t['possible']:return
            must(set(t['solved'])<=set(owners),'unknown owner')
            must(t['total']==len(owners)==len(t['solved'])+t['zero_by_witness'],'partial floors')
            expected={}
            for sku,positions in owners.items():
                floors+=1
                if sku in t['solved']:
                    z=np.zeros(len(cols));z[positions]=1.
                    ans=t['solved'][sku];self.certify(region,ans,objective=z)
                    must(ans['feasible'],'missing floor')
                    if ans['value']>1.e-9:expected[sku]=scale*ans['value']
                else:must(all(t['whole']['solution'].get(cols[j],0.)<=0. for j in positions),'nonzero floor witness')
            match(expected,t['positive'])
        for handle,sides in doc['endpoints'].items():
            must(set(sides)=={'low','high'},'missing endpoint')
            for endpoint,r in sides.items():
                flag=r['status'];statuses[flag]+=1
                ok=inputs[handle]['tests'][endpoint]['valid']
                must((flag=='outside_domain')==(not ok),'incorrect rejection')
                if not ok:continue
                t=recalculated(handle,endpoint)
                altered=np.count_nonzero(np.any(~np.isclose(a,t,rtol=2.e-12,atol=2.e-13),axis=0))
                if flag!='solved':
                    must(flag in ('no_path','unchanged')and altered==0,'discarded meter response')
                    continue
                must(altered==r['changed']>0,'changed column count')
                name=r['case'];checked.add(name)
                answer=doc['solves'][name]
                system=t,b,e,keys,cols
                self.certify(system,answer['repair'],elastic=True)
                exact=answer['exact']
                if exact:self.certify(system,exact)
                else:must(answer['repair']['value']>=1.e-7,'missing strict test')
                must(answer['strict']==bool(exact and exact['feasible']),'strict flag')
                radius=0. if answer['strict']else answer['repair']['value']+replay['buffer']
                close(answer['radius'],radius)
                minima(t,radius,answer['near'])
                if 'same_as'in answer['prior']:
                    must(answer['prior']['same_as']=='near'and radius==org['radius'],'crossed regions')
                else:minima(t,org['radius'],answer['prior'])
        must(set(doc['solves'])==checked and dict(statuses)==doc['coverage'],'incomplete response log')
        self.stats.setdefault('response',{})[scope]=dict(status=dict(statuses),distinct=len(checked),product_tests=floors)

    def organization(self):
        org=self.doc('enterprise');results={}
        for scope,record in org.get('blocks',{}).items():
            if record['status']!='projected':
                results[scope]=record['status'];continue
            scenario=org.get('alternatives',{}).get(record.get('premise'))
            must(bool(scenario)==('premise'in record),'premise binding')
            z=record['proof'];a,b,e,keys,columns=self.system(z,record.get('roster',scope),scenario)
            q=(a,b,e,keys,columns);scale=z['shape']['scale']
            names=collections.defaultdict(set)
            for i in columns:
                for k,v in self.labels[i].items():names[k,v].add(i)
                for t in self.own[i]:names['provider',t].add(i)
            for h,v in z['groups'].items():
                expected=set.intersection(*(names[k,x]for k,x in z['descriptions'][h].items()))
                must(expected==set(v)and len(v)==len(expected),'group membership')
            stages=[(q,z['exact'])]
            if z['corridor']:
                close(z['radius'],z['exact']['repair']['value']+z['additional_tolerance'])
                stages.append(((a,b+e*z['radius'],e,keys,columns),z['corridor']))
            for region,d in stages:
                self.certify(region,d['original'])
                self.certify(region,d['repair'],elastic=True)
                must(set(d['scores'])==set(z['groups'])==set(d['ranking']),'partial ranking')
                for i,section in d['levels'].items():
                    audience=set(z['groups'][i]);stats=d['scores'][i]
                    target=np.array([float(c in audience)for c in columns])
                    if 'same_as'in section:
                        alias=section['same_as']
                        must(audience==set(z['groups'][alias]),'alias')
                        section=d['levels'][alias]
                    self.certify(region,section['deleted'],cap=target)
                    flag=not section['deleted']['feasible']
                    must(stats['needed']==(flag and d['original']['feasible']),'need flag')
                    if flag:
                        self.certify(region,section['repair'],cap=target,elastic=True)
                        if section['repair']['feasible']:
                            close(stats['removed_error'],section['repair']['value'])
                            close(stats['incremental_error'],max(0.,section['repair']['value']-d['repair']['value']))
                        else:must(stats['removed_error']is None,'structural omission')
                    else:close(stats['min_fraction'],0.)
                    if stats['needed']:
                        self.certify(region,section['min_mass'],objective=target)
                        close(stats['min_fraction'],section['min_mass']['value'])
            active,report=stages[-1]
            for k,p in z['exposure'].items():
                vec=np.array([float(self.inv[c]['product']==k)for c in columns])
                self.certify(active,p['lo'],objective=vec);self.certify(active,p['hi'],objective=-vec)
                close(p['minimum'],scale*p['lo']['value']);close(p['maximum'],-scale*p['hi']['value'])
            small=z['singleton'];untouched=set(small['common_witness']);targets=set(small['solved'])
            must(untouched.isdisjoint(targets)and untouched|targets==set(columns),'lost singleton')
            must(not untouched.intersection(t for t,x in report['original']['solution'].items()if x),'invalid joint deletion')
            for k,p in small['solved'].items():
                vec=np.array([float(c==k)for c in columns])
                self.certify(active,p,cap=vec)
                if 'minimum'in p:self.certify(active,p['minimum'],objective=vec)
            for k,v in z['without_measurement'].items():
                if 'status'in v:continue
                keep=[j for j,t in enumerate(keys)if t not in (k+'-',k+'+')]
                self.certify((a[keep],b[keep],e[keep],[keys[i]for i in keep],columns),v,elastic=True)
            if 'responses'in self.manifest['documents']:self.response(scope,q,z)
            results[scope]=dict(rows=len(b),columns=len(columns),groups=len(z['groups']),
                       checked_omissions=small['checked'],necessary=sum(t['needed']for t in report['scores'].values()))
        self.stats.update(ledger=org['status'],equations=results,proofs=self.nproof,largest_proof_error=max(self.errors,default=None))


def check(base):
    audit=Audit(base/'delivery')
    audit.integrity()
    audit.pairs()
    audit.organization()
    return audit.stats

if __name__=='__main__':
    for name in sys.argv[1:]:
        path=(HOME/'runs'/name).resolve()
        must(path.parent==HOME/'runs','outside run tree')
        lock=path/'seal.json'
        result=check(path)
        result.update(run=name,seal=hashlib.sha256(lock.read_bytes()).hexdigest())
        print(json.dumps(result,ensure_ascii=False,indent=2))
        p=HOME/'validation'/'verified'
        p.mkdir(exist_ok=True)
        (p/(name+'.json')).write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
