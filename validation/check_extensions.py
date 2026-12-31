"""Independent numerical checks for full factorial physical perturbations and control evidence.

Use document inputs, NumPy, and the independent numerical validator only. Do not
import the production code, a linear programming engine, or any grading code.
"""
from pathlib import Path
import hashlib,itertools,json,sys,collections,math
from check_delivery import Audit,must,close,match,key,load,HOME,read_program,np
from datetime import datetime,timezone

def canon(obj):return json.dumps(obj,separators=(',',':'),ensure_ascii=False,sort_keys=True,allow_nan=False).encode('utf-8')
def sha(data):return hashlib.sha256(data).hexdigest()
def conv(q,s,t):
    if s==t:return float(q)
    for dim in (dict(t=1000.,kg=1.,g=.001,mg=.000001),dict(MWh=3600.,kWh=3.6,MJ=1.,GJ=1000.,kJ=.001),dict(m3=1000.,L=1.,mL=.001)):
        if s in dim and t in dim:return float(q)*dim[s]/dim[t]
    raise ValueError('incommensurate '+s+'/'+t)


def two_sided(collection,definitions):
    labels=sorted(collection)
    must(labels,'empty projection')
    mat=np.array([collection[k]for k in labels]).T
    must(mat.shape==(len(definitions),len(labels)) and np.isfinite(mat).all(),'observation matrix')
    signs=[];rhs=[];elastic=[];names=[]
    for row,v in zip(mat,definitions):
        for i,m in ((-1.,'low'),(1.,'high')):
            if v[m] is None:continue
            scale=v['normal'];signs.append(i*row/scale)
            rhs.append(i*v[m]/scale);elastic.append(v['elastic']/scale);names.append(v['key']+('-' if i<0 else '+'))
    return np.array(signs),np.array(rhs),np.array(elastic),names,labels


class Hull:
    """Keep all observed values and exact change masks. Rebuild every nonempty or empty release."""
    def __init__(self,report):
        self.report=report
        self.buckets=collections.defaultdict(set);self.counts=collections.Counter()
        self.columns={};self.origins={}
        for z in report['subsets'].values():
            for h,item in z['support'].items():
                c,pt=item['origin'];address=c,tuple(pt)
                must(h==key('c',item['values']),'support id')
                must(self.origins.setdefault(address,h)==h,'origin collision')
    def push(self,case,point,mask,row):
        row=tuple(row)
        if row not in self.columns:self.columns[row]=key('c',row)
        h=self.columns[row]
        self.buckets[mask].add(h);self.counts[mask]+=1
        origin=case,point
        if origin in self.origins:must(h==self.origins.pop(origin),'unwitnessed point')
    def replay(self,audit,axes):
        must(not self.origins,'missing support')
        doc=self.report
        data={h:v for v,h in self.columns.items()};exact=set()
        must(len(data)==len(self.columns),'alias of distinct values')
        n=1<<len(axes)
        must(set(doc['subsets'])==set(map(str,range(n))),'missing subset')
        sizes=[]
        for i in range(n):
            rec=doc['subsets'][str(i)];allow=set(rec['free'])
            must(allow=={ax for j,ax in enumerate(axes)if (1<<j)&i},'release definition')
            parts=[k for k in self.buckets if not k&~i]
            keys=sorted(set.union(*(self.buckets[k]for k in parts)))
            must(rec['count']==sum(self.counts[k]for k in parts)and rec['unique']==len(keys) and
                 rec['columns_sha256']==sha(canon(keys)),'incomplete release population')
            if 'alias'in rec:
                src=doc['subsets'][rec['alias']]
                must(src['columns_sha256']==rec['columns_sha256'],'false reuse')
            else:src=rec
            ans=src['answer']
            P=two_sided({k:data[k]for k in keys},doc['physical_rows'])
            audit.certify(P,ans['repair'],elastic=True)
            close(rec['minimum'],ans['repair']['value'])
            if ans['strict'] is not None:audit.certify(P,ans['strict'])
            else:must(rec['minimum']>=1e-7,'strict check absent')
            ok=bool(ans['strict']and ans['strict']['feasible'])
            must(ok==rec['exact'],'strict status')
            if ok:exact.add(frozenset(allow))
            values=(ans['strict']if ok else ans['repair'])['solution']
            match({k:q for k,q in values.items() if k!='~slack'and q},{k:v['amount']for k,v in rec['support'].items()})
            for h,w in rec['support'].items():
                must(h in data and tuple(w['values'])==data[h],'wrong support vector')
                cid,pt=w['origin']
                original=audit.inv[cid]['point'][audit.axis]
                must(all(axis in allow or audit.levels[pt[j]]==original for j,axis in enumerate(axes)),'witness outside domain')
            for j,q in enumerate(doc['physical_rows']):
                close(rec['prediction'][q['key']],math.fsum(z['amount']*z['values'][j] for z in rec['support'].values()))
            sizes.append(len(keys))
        close(doc['initial'],doc['subsets']['0']['minimum'])
        close(doc['expanded'],doc['subsets'][str(n-1)]['minimum'])
        required={a for a in exact if a and not any(b<a for b in exact)}
        must(required==set(map(frozenset,doc['minimal_releases'])),'incorrect minimal releases')
        return dict(releases=n,points=sum(self.counts.values()),distinct=sizes[-1],strict=len(exact),minimal=len(required))


class External(Audit):
    def controls(self,reference,candidates):
        results={}
        for k,v in self.references.items():
            design=v['design'];data=candidates[k]
            must(len(data)==v['count']and set(v['domain'])=={self.inv[t]['product']for t in data},'scope')
            if not data:
                must(v['status']=='no_counterpart'and k not in reference,'empty design');continue
            pr=v['proof'];raw=design['reference'];basis=v['unit'];unit=conv(raw['amount'],raw['unit'],basis)
            names=sorted(e['channel']for e in design['observations'])
            target=pr['target'];must(set(names)==set(target),'missing test')
            for x in design['observations']:
                label=x['channel'];measure=target[label]
                num,den=measure['unit'].split('/');must(den==basis,'control unit')
                close(conv(x['total'],x['unit'],num)*x['multiplier']/unit,measure['amount'])
                close(measure['amount'],measure['scale'])
            pop=collections.defaultdict(list)
            for c,row in data.items():
                h=key('c',row);pop[h].append(c)
                match(row,pr['columns'][h])
            must({h:sorted(t)for h,t in pop.items()}==pr['membership']and set(pop)==set(pr['columns']),'control duplicates')
            for name,stats in pr['marginal'].items():
                line=[p[name]for p in data.values()]
                close(min(line),stats['low']);close(max(line),stats['high'])
                must(stats['inside']==(min(line)<=target[name]['amount']<=max(line)),'interval membership')
            tests={};distance={}
            for what,answer in [('distances',distance),('feasibility',tests)]:
                for h,test in pr[what].items():
                    subset=test['keys'];must(h==key('set',subset) and set(subset)<=set(names),'test names')
                    rows=[dict(key='~sum',low=1.,high=1.,normal=1.,elastic=0.)]
                    for name in subset:
                        t=target[name]
                        rows.append(dict(key=name,low=t['amount'],high=t['amount'],normal=t['scale'],elastic=t['scale']))
                    cols={j:[1.]+[z[nm]for nm in subset]for j,z in pr['columns'].items()}
                    P=two_sided(cols,rows)
                    self.certify(P,test['proof'],elastic=what=='distances')
                    answer[frozenset(subset)]=test['proof'].get('value') if what=='distances'else test['proof']['feasible']
            top=frozenset(names);full=tests[top]
            close(distance[top],pr['radius'])
            must(full==pr['joint']==(v['status']=='compatible'),'control label')
            bad={x for x,b in tests.items()if not b};yes=set(tests)-bad
            minimal={x for x in bad if not any(y<x for y in bad)}
            must(minimal==set(map(frozenset,pr['minimum_sets'])),'wrong conflict family')
            for size in range(1,len(names)+1):
                for subset in itertools.combinations(names,size):
                    x=set(subset)
                    must(any(y<=x for y in bad)!=any(x<=y for y in yes),'unsupported subset conclusion')
            for name in names:
                expected=distance[top]-distance[top-{name}]
                close(max(expected,0.),pr['cuts'][name]['gain'])
                must(pr['cuts'][name]['conflict_count']==sum(name in x for x in minimal),'conflict count')
            close(reference[k]['initial'],distance[top],tol=1e-7)
            results[k]=dict(observations=len(names),products=len(v['domain']),minimum_conflicts=len(minimal),radius=distance[top])
        return results

    def prices(self,sys_,radius,sales):
        if sales['status']!='tested':return dict(status=sales['status'])
        a,b,e,names,columns=sys_
        items=self.ledger['revenue']
        total=math.fsum(q['amount']for q in items)
        groups={k:self.items[self.inv[k]['product']]['group']for k in columns}
        must(set(groups.values())=={z['key']for z in items},'sales group mismatch')
        share={z['key']:z['amount']/total for z in items}
        mask={k:np.array([float(groups[c]==k)for c in columns])for k in share}
        exact={z['key']for z in items if z['relation']=='exact'}
        must(exact and all(q>0 for q in share.values()),'undefined inverse scale')
        # Recover the common inverse conversion, test both transformed and original domains.
        ids=names.copy();matrix=list(np.column_stack((a,-b-e*radius,np.zeros(len(b)))))
        target=[0.]*len(b)
        for k,w in share.items():
            if k in exact:
                ids.append('required/'+k);matrix.append(np.r_[-mask[k],0.,0.]);target.append(-w)
            ids.append('permitted/'+k);matrix.append(np.r_[mask[k],0.,-w]);target.append(0.)
        ids.append('floor');matrix.append(np.r_[np.zeros(len(columns)+1),-1.]);target.append(-1.)
        problem=(np.stack(matrix),np.array(target),np.zeros(len(target)),ids,columns+['~inverse','~ratio'])
        proof=sales['direct']['proof']
        self.certify(problem,proof,objective=np.r_[np.zeros(len(columns)+1),1.])
        opt=None
        if proof['feasible']:
            soln=proof['solution'];opt=proof['value'];den=soln['~inverse'];must(den>0,'reciprocal')
            close(opt,sales['direct']['minimum_estimate']);close(opt,soln['~ratio'])
            physical=np.array([soln.get(c,0.)/den for c in columns])
            must(float(max(a@physical-b-e*radius))<1.e-7,'quantity constraints')
            for k,w in share.items():
                q=float(mask[k]@physical)
                must(q-opt*w/den<1.e-7 and(k not in exact or w/den-q<1.e-7),'price witness')
        else:must(sales['direct']['status']=='no_finite_candidate','unsupported ratio')
        count=0
        for check in sales['grid']+[sales['last_excluded'],sales['first_supported']]:
            if not check:continue
            ids=names.copy();matrix=list(np.column_stack((a,np.zeros(len(b)))))
            for k,w in share.items():
                if k in exact:
                    ids.append('sale/'+k+'-');matrix.append(np.r_[-mask[k],w])
                ids.append('sale/'+k+'+');matrix.append(np.r_[mask[k],-w*check['ratio']])
            add=len(ids)-len(b)
            prob=(np.stack(matrix),np.r_[b,np.zeros(add)],np.r_[e,np.zeros(add)],ids,columns+['~quantity_per_revenue'])
            q=check['proof'];self.certify(prob,q,elastic=True)
            if q['feasible']:close(check['margin'],radius-q['value'])
            must(check['allowed_at_radius']==(q['feasible']and q['value']<=radius and opt is not None and check['ratio']>=opt),'ratio label')
            count+=1
        return dict(status=sales['status'],optimum=opt,additional_checks=count)

    def frontier(self):
        bounds=self.doc('boundaries')['layers'];competitors=self.doc('competitors')
        projected={k for k,z in self.org.get('blocks',{}).items()if z['status']=='projected'}
        must(set(bounds)==projected,'missing meter checks')
        stats=self.stats['frontier']={}
        for case,x in self.inv.items():
            program,slots=self.rules['bindings'][x['program']]
            meters=self.rules['patterns'][program]['meters'];levels=self.activity[x['result']]['meters']
            self.layers[case]={tag:(levels[tag],m['unit'])for tag,m in meters.items()}
        for scope,f in bounds.items():
            entry=self.org['blocks'][scope];p=entry['proof']
            q=self.system(p,entry.get('roster',scope),self.org.get('alternatives',{}).get(entry.get('premise')))
            a,b,e,keys,cols=q
            decisions=(p['corridor']or p['exact'])['scores']
            must({k for k,v in decisions.items()if v['needed']}==set(f['keys']),'unexamined critical group')
            seen={};omit=set()
            for name,h in f['keys'].items():
                selected=set(p['groups'][name])
                must(h==key('sub',sorted(selected)),'subset identity')
                if selected==set(cols):omit.add(h)
                elif h not in seen:seen[h]=np.array([float(cid in selected)for cid in cols]+[0.])
            must(omit==set(f['all_columns']),'no-production mask')
            one={z['key']+s:(z,t)for z in p['bands']if z['elastic']>0. for s,t in (('-','less'),('+','more'))if z['key']+s in keys}
            must(set(f['axes'])==set(one),'boundary axes')
            for key_,(z,direction)in one.items():
                check=f['axes'][key_]
                must(check==dict(meter=z['key'],sign=direction,unit=z['unit'],scale=z['elastic']),'boundary magnitude')
            must(set(f['domains'])==({'fixed','near'}if p['radius']>0 else {'fixed'}),'missing radius')
            raw=stats[scope]=dict(groups=len(seen),axes=len(one),domains={})
            for name,domain in f['domains'].items():
                offset=0. if name=='fixed'else p['radius']
                close(domain['radius'],offset)
                queries=domain['queries'];n=0;possible=0;skipped=0
                must(set(queries)==set(seen) and set(domain['unrestricted'])==set(one),'incomplete axis computation')
                for label,unrestricted in domain['unrestricted'].items():
                    j=keys.index(label)
                    shift=np.zeros(len(keys));shift[j]=-e[j]
                    P=np.column_stack((a,shift));rhs=b+e*offset
                    objective=np.r_[np.zeros(len(cols)),1.]
                    ini=(P,rhs,np.zeros(len(keys)),keys,cols+['~gap'])
                    self.certify(ini,unrestricted,objective=objective)
                    for h,mask in seen.items():
                        if not unrestricted['feasible']:
                            must(label not in queries[h],'stale subset')
                            skipped+=1;continue
                        extra=(np.vstack((P,mask)),np.r_[rhs,0.],np.zeros(len(keys)+1),keys+['~excluded'],cols+['~gap'])
                        value=queries[h][label];answer=value['proof']
                        self.certify(extra,answer,objective=objective);n+=1
                        if answer['feasible']:
                            gap=max(0.,answer['value']);possible+=1
                            close(value['fraction'],gap);close(value['amount'],one[label][0]['elastic']*gap)
                            close(value['increment'],max(0.,gap-unrestricted['value']))
                for h,values in queries.items():
                    order=sorted([i for i,w in values.items()if w['proof']['feasible']],key=lambda i:(values[i]['fraction'],i))
                    must(order==domain['order'][h],'boundary rank')
                must(n+skipped==domain['count']==len(one)*len(seen)and skipped==domain['monotone'],'missing boundary cases')
                raw['domains'][name]=dict(independent=n,excluded_by_inclusion=skipped,feasible=possible)
            if scope in competitors:raw['revenue']=self.prices(q,p['radius'],competitors[scope]['sales'])

    def factorial(self):
        st=self.doc('stress');grid=st['grid'];rules=self.doc('rules');params=self.doc('parameters')
        self.rules=rules
        self.references=self.doc('analogues')['controls'];self.org=self.doc('enterprise')
        self.axis=grid['base_axis'];self.levels=grid['levels'];axes=grid['axes'];bindings=grid['bindings']
        must(set(axes)==set(bindings) and len(self.levels)==3 and not grid['excluded'],'incomplete or unsupported group')
        verify={}
        for j,axis in enumerate(axes):
            for k,mode in bindings[axis].items():
                must(k not in verify and sorted(mode)==[0,1,2] and k in params,'invalid parameter release')
                verify[k]=(j,mode)
        groups={};systems={};candidates=collections.defaultdict(dict);assignment=collections.defaultdict(list)
        for k,t in self.org.get('blocks',{}).items():
            if t['status']!='projected':continue
            w=t['proof'];s=w['shape'];r=st['organization'][k]
            close(r['initial'],w['exact']['repair']['value'],tol=1e-7)
            must(not w['aux'],'unsupported auxiliary column')
            sites=systems['organization',k]=Hull(r)
            head,*entries=r['physical_rows']
            must(head['low']==s['low']and head['high']==s['high']and head['normal']==s['scale']and not head['elastic'],'wrong output')
            for m,band in zip(entries,w['bands'],strict=True):
                must(all(m[name]==band[name]for name in m)and band['parts']==[dict(meter=m['key'])],'wrong band')
            for cid in w['matrix']['labels']:assignment[cid].append((sites,w))
        groups=collections.defaultdict(list)
        for k,t in self.references.items():
            if t['status']=='no_counterpart':
                must(not any(a['technology']['route']in t['design']['routes'] for a in self.inv.values()),'missed route')
                continue
            r=st['reference'][k];design=t['design'];target=t['proof']['target']
            sites=systems['reference',k]=Hull(r)
            head,*entries=r['physical_rows']
            must(head==dict(low=1.,high=1.,normal=1.,key='total',elastic=0.),'wrong sum')
            order=sorted(target)
            for nm,row in zip(order,entries,strict=True):
                m=target[nm]
                must(row['key']==nm and row['low']==row['high']==m['amount']and row['normal']==row['elastic']==m['scale'],'control mismatch')
            for route in design['routes']:
                groups[route].append((sites,k,order,t['unit'],{j:x['unit'].split('/')[0]for j,x in target.items()}))
        must({('reference',k)for k in st['reference']}|{('organization',k)for k in st['organization']}==set(systems),'lost envelope')
        acc=hashlib.sha256();seen=set();counts=collections.Counter()
        ingredients={'sugar','tea','coffee','rapeseed_oil','soy','minor'}
        scenarios=list(itertools.product(range(len(self.levels)),repeat=len(axes)))
        for model in self.manifest['models']:
            case=model['case'];row=self.inv[case];prod=row['product'];route=row['technology']['route']
            must(case not in seen,'duplicate case');seen.add(case)
            base=self.levels.index(row['point'][self.axis]);template,bind=rules['bindings'][row['program']]
            spec=rules['patterns'][template]
            changes={}
            for name,slot in bind:
                if name not in verify:continue
                j,mode=verify[name]
                must(mode[base]==slot,'base dependency')
                changes[name]=j,[params[name]['values'][r]for r in mode]
            for pt in scenarios:
                mask=sum(2**j for j,slot in enumerate(pt)if slot!=base)
                adjusted={k:c[pt[j]]for k,(j,c)in changes.items() if pt[j]!=base}
                nodes=read_program(spec,bind,params,adjusted)
                qty={k:nodes[z['quantity']]for k,z in spec['flows'].items()}
                must(min(qty.values())>=-1.e-10,'negative input')
                qty={k:y for k,y in qty.items()if y>1.e-15}
                flow={k:nodes[z['node']]for k,z in spec['meters'].items()}
                counts[prod]+=1
                if not mask:
                    match(flow,self.activity[row['result']]['meters']);match(qty,self.activity[row['result']]['quantities'])
                acc.update(canon([case,pt,flow,qty]))
                def meter(tag,u):return conv(flow[tag],spec['meters'][tag]['unit'],u)
                for hull,port in assignment[case]:
                    shape=port['shape'];unit=meter(shape['driver'],shape['unit']);scale=shape['scale']
                    vec=[scale]+[meter(z['key'],z['unit'])/unit*scale for z in port['bands']]
                    hull.push(case,pt,mask,vec)
                for hull,k,names,basis,units in groups[route]:
                    denom=meter('volume' if basis=='L'else 'product',basis)
                    rowref={}
                    for id_ in names:
                        u=units[id_]
                        if id_ in ingredients:
                            x=conv(qty[id_],self.ft[spec['flows'][id_]['source']]['unit'],u) if id_ in qty else 0.
                        elif id_ in ('juice_received','single_strength') and route=='tea'and id_ not in flow:x=0.
                        else:x=meter(id_,u)
                        rowref[id_]=x/denom
                    if not mask:candidates[k][case]=rowref
                    hull.push(case,pt,mask,[1.]+list(rowref.values()))
        must(seen==set(self.inv)and grid['base_cases']==len(seen),'base population')
        must(set(counts)==set(grid['per_product']),'products')
        for k,q in counts.items():must(grid['per_product'][k]==dict(completed=q,expected=q,rejected=0),'per product')
        must(sum(counts.values())==grid['valid']==grid['expected']==len(self.inv)*len(scenarios),'grid size')
        must(acc.hexdigest()==grid['stream_sha256'],'stream mismatch '+acc.hexdigest()+' '+grid['stream_sha256'])
        self.stats.update(models=len(seen),grid=sum(counts.values()),stream=acc.hexdigest(),releases={})
        for (layer,k),hull in systems.items():
            self.stats['releases'][layer+'/'+k]=hull.replay(self,axes)
        self.stats['controls']=self.controls(st['reference'],candidates)

def run(name):
    folder=HOME/'runs'/name
    must(folder.parent==HOME/'runs','bad folder')
    seal=folder/'seal.json'
    digest=sha(seal.read_bytes());track=load(seal)['delivery']
    for path,h in track.items():
        if path.startswith('docs/')or path=='manifest.json':
            must(sha((folder/'delivery'/path).read_bytes())==h,'changed '+path)
    reader=External(folder/'delivery')
    reader.factorial()
    reader.frontier()
    out=reader.stats
    out.update(run=name,seal=digest,proofs=reader.nproof,max_error=max(reader.errors,default=0.))
    path=HOME/'validation'/'verified'/(name+'-extensions.json')
    path.write_text(json.dumps(out,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(name,out['grid'],len(out['releases']),len(out['controls']),out['proofs'],out['max_error'],flush=True)

if __name__=='__main__':
    for label in sys.argv[1:]:run(label)
