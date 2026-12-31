"""Counterfactual subsets of consumers for shared physical assumptions.

An unrestricted production mixture has duplicate columns whenever all relevant
measurements per functional output agree. A proper nonempty subset update then
induces the same feasible total-measurement domain regardless of which copies
are selected. Product minima still depend on whether either side has one copy.
"""
from pathlib import Path
from collections import defaultdict,Counter
import sys,math,operator,json,gzip,hashlib
import numpy as np
from scipy.optimize import linprog

def need(x,k):
    if not x:raise ValueError(str(k))
def close(x,y):need(math.isclose(x,y,rel_tol=3.e-8,abs_tol=1.e-8),(x,y))
def sha(d):return hashlib.sha256(d).hexdigest()
def pack(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()
def mask_sets(n):
    """Extreme class counts, preserving singleton status on both sides."""
    need(n>0,'empty cohort')
    if n<=4:return [(j,j)for j in range(1,n+1)]
    return [(1,1),(2,n-2),(n-1,n-1),(n,n)]

OPS={'+':operator.add,'-':operator.sub,'*':operator.mul,'/':operator.truediv,'^':operator.pow,
     'min':min,'max':max}
def rate(source,to):
    if source==to:return 1.
    for d in [{'mg':1.e-6,'g':.001,'kg':1.,'t':1000.},{'L':1.,'mL':.001,'m3':1000.},
              {'MJ':1.,'kJ':.001,'GJ':1000.,'MWh':3600.,'kWh':3.6}]:
        if source in d and to in d:return d[source]/d[to]
    raise ValueError('incompatible units')

def paths(rule):
    """Recover structural links from the terminals, independently of the report."""
    links=defaultdict(set)
    for name,record in rule['meters'].items():
        todo=[record['node']];seen=set()
        while todo:
            j=todo.pop()
            if j in seen:continue
            seen.add(j);op=rule['nodes'][j]
            if op[0]=='read':links[op[1]].add(name)
            elif op[0]!='num':todo.extend(op[1:])
    return links

def meter_values(rule,args,names):
    vals=[]
    for t in rule['nodes']:
        if t[0]=='num':x=t[1]
        elif t[0]=='read':x=args[t[1]]
        else:x=OPS[t[0]](vals[t[1]],vals[t[2]])
        vals.append(x)
    return {k:vals[rule['meters'][k]['node']] for k in names if k in rule['meters']}

def prepare(b):
    rules,inv=b['rules'],b['inventory']
    old=b['responses']['scopes'];names=set();changed=defaultdict(dict)
    jobs=set();spec={}
    for s,g in old.items():
        model=b['enterprise']['blocks'][s]['proof']
        need(not model['aux']and all(t['parts']==[dict(meter=t['key'])]for t in model['bands']),'requires direct measurements')
        names.update(v['key']for v in model['bands']);names.add(model['shape']['driver'])
        for key,trials in g['endpoints'].items():
            for edge,state in trials.items():
                if state['status']=='solved':jobs.add((key,edge))
    lookup={j:paths(t)for j,t in rules['patterns'].items()}
    for k,edge in sorted(jobs):
        a=b['intervention']['experiments'][k];v=b['parameters'][a['key']]
        need(a['role']=='parameter' and a['tests'][edge]['valid'],'invalid intervention')
        spec[k,edge]=(a['key'],v['values'][0 if edge=='low'else 2])
    if jobs:
        for case,r in sorted(inv.items()):
            template,bind=rules['bindings'][r['program']];q=rules['patterns'][template]
            base=[b['parameters'][p]['values'][i]for p,i in bind]
            inputs=defaultdict(list)
            for j,(p,i)in enumerate(bind):inputs[p].append(j)
            hit={bind[j][0]for j,meters in lookup[template].items()if names&meters}
            for p in sorted(hit):
                for edge in ('low','high'):
                    label='parameter/'+p,edge
                    if label not in jobs:continue
                    new=list(base)
                    for j in inputs[p]:new[j]=spec[label][1]
                    changed[label][case]=meter_values(q,new,names)
    return changed

def measures(rule,model):
    shape=model['shape'];driver=shape['driver']
    den=rate(rule['meters'][driver]['unit'],shape['unit'])
    terms=[];labels=model['matrix']['rows']
    for z in model['bands']:
        name=z['key'];ratio=rate(rule['meters'][name]['unit'],z['unit'])/den*(shape['scale']/z['normal'])
        terms.append((name,ratio,[(labels.index(name+mark),sign)for mark,sign in (('-',-1.),('+',1.)) if name+mark in labels]))
    return driver,terms

def rebuild(changes,model,columns,normal):
    a=normal.copy()
    for index,(case,k)in enumerate(columns):
        if case not in changes:continue
        data=changes[case];driver,terms=k
        need(data[driver]>0.,'invalid denominator')
        for name,ratio,slots in terms:
            q=data[name]*ratio/data[driver]
            for j,sign in slots:a[j,index]=sign*q
    return a

class Bound:
    """LPs over distinct physical columns. Keep normalized primal/dual evidence."""
    def __init__(self,m):
        self.b=np.array(m['rhs']);self.e=np.array(m['elastic'])
        self.rows=m['rows'];self.cols={};self.V=[];self.evidence={};self.reuses=0;self.calls=0
        self.max_error=0.
    def register(self,v):
        code=tuple(v)
        if code not in self.cols:
            self.cols[code]=len(self.V);self.V.append(code)
        return self.cols[code]
    def table(self,indices):
        key=tuple(sorted(indices))
        return key,np.asarray([self.V[i]for i in key],dtype=float).T
    def solve(self,table,objective=None,radius=None):
        label,a=table;repair=objective is None
        if repair:
            h=np.column_stack((a,-self.e));b=self.b
            c=np.zeros(h.shape[1]);c[-1]=1.
        else:
            h=a;b=self.b+radius*self.e
            c=np.fromiter((j in objective for j in label),dtype=float,count=len(label))
        errors=[]
        for method,pre in [('highs-ds',False),('highs-ds',True),('highs-ipm',False),('highs-ipm',True)]:
            self.calls+=1
            opt={'presolve':pre,'primal_feasibility_tolerance':1.e-9,'dual_feasibility_tolerance':1.e-9}
            fit=linprog(c,A_ub=h,b_ub=b,bounds=(0,None),method=method,options=opt)
            if not fit.success:
                errors.append(str(fit.status));continue
            x=fit.x;y=fit.ineqlin.marginals;best=float(fit.fun)
            error=float(max(0.,abs(y@b-best),abs(c@x-best),max(h@x-b),max(y@h-c),max(y),-min(x)))
            if error>3.e-9:errors.append(error);continue
            self.max_error=max(self.max_error,error)
            cert=dict(value=best,shadow=y.tolist(),supply=[[int(j),float(v)]for j,v in zip(label,x)if v>0.])
            token=sha(pack(cert))[:24]
            need(self.evidence.setdefault(token,cert)==cert,'collision')
            return token
        raise ValueError(('unverified optimum',errors))

class Pool:
    def __init__(self,b,scope):
        self.scope=scope;self.b=b;self.g=b['responses']['scopes'][scope]
        block=b['enterprise']['blocks'][scope];self.model=m=block['proof'];rows=m['matrix']
        self.lp=Bound(rows);self.control=np.array(rows['matrix'],float)
        self.cache={};self.floors={};self.columns=[];self.group=defaultdict(list)
        self.proofs={};self.previous=m['radius']
        self.all_members=set(m['exposure']);self.scale=m['shape']['scale']
        self.payload=dict(missing=block['suspended'],unit=m['shape']['unit'],scale=self.scale,prior=self.previous,
                 buffer=b['responses']['buffer'],count=len(self.all_members),events=[],groups=0,representatives=0,
                 subsets=0,solved=0)
        rules=b['rules'];templates={}
        for index,c in enumerate(rows['labels']):
            row=b['inventory'][c];t=rules['bindings'][row['program']][0]
            if t not in templates:templates[t]=measures(rules['patterns'][t],m)
            self.columns.append((c,templates[t]))
            self.group[row['product']].append(index)
        need(self.group.keys()==self.all_members,'missing product')
        self.baseline=self.coalesce(self.control)
        self.payload['base']=self.analyze(self.baseline,self.previous)
        self.check_old(self.payload['base'],self.g['effect']['nominal'],self.g['effect']['original_positive'])
    def coalesce(self,M):
        return {k:tuple(sorted({self.lp.register(M[:,j]) for j in ix}))for k,ix in self.group.items()}
    def analyze(self,columns,archived_radius=None):
        use=defaultdict(list)
        for k,a in columns.items():
            for j in a:use[j].append(k)
        key=tuple(sorted(use))
        if key not in self.cache:
            table=self.lp.table(key)
            self.cache[key]=self.lp.solve(table)
        else:
            self.lp.reuses+=1;table=None
        repair=self.cache[key];w=self.lp.evidence[repair]
        v=w['value'];near=0. if v<=1.e-10 else v+self.payload['buffer']
        # When reproducing a historical problem use its exact saved radius.
        # A difference below the solver tolerance can still move a steep floor.
        if archived_radius is not None:
            need(abs(near-archived_radius)<=3.e-9,'changed response corridor')
            near=archived_radius
        # The minimum-slack solution is feasible in both wider corridors.
        sub={use[j][0] for j,qty in w['supply']if len(use[j])==1 and qty>0}
        data=dict(value=v,witness=repair,radius=near,unique=len(key))
        for d,r in [('near',near),('prior',self.previous)]:
            if r<v-3.e-9:
                data[d]=None;continue
            if v>r+1.e-10:raise ArithmeticError(('undecided prior',v,r))
            answers={}
            for member in sorted(sub):
                target=tuple(j for j in columns[member]if len(use[j])==1)
                cachekey=(key,target,r)
                if cachekey not in self.floors:
                    if table is None:table=self.lp.table(key)
                    self.floors[cachekey]=self.lp.solve(table,set(target),r)
                else:self.lp.reuses+=1
                answers[member]=self.floors[cachekey]
            data[d]=answers
        uid=sha(pack(data))[:24]
        need(self.proofs.setdefault(uid,data)==data,'response collision')
        return uid
    def check_old(self,q,r,positive):
        data=self.proofs[q]
        close(data['value'],r)
        values={p:self.lp.evidence[k]['value']for p,k in data['near'].items()}
        for k in set(positive)|set(values):close(positive.get(k,0.)/self.scale,values.get(k,0.))
    def apply(self,label,changes):
        source,edge=label
        job=self.g['endpoints'][source][edge]
        if job['status']!='solved':return
        mat=rebuild(changes,self.model,self.columns,self.control)
        need(sha(np.asarray(mat,dtype='<f8').tobytes())==job['case'],('wrong physical patch',label))
        exp=self.g['solves'][job['case']];self.payload['solved']+=1
        active=self.coalesce(mat)
        new=self.analyze(active,exp['radius']);self.check_old(new,exp['repair']['value'],exp['near']['positive'])
        archived=active
        # Retain the exact sealed replay above. For local comparisons restore
        # unchanged cells before forming equivalence classes. This is the
        # same absolute/relative noise test as the sealed meter propagation.
        equivalent=np.isclose(mat,self.control,rtol=1.e-13,atol=1.e-14)
        active=self.coalesce(np.where(equivalent,self.control,mat))
        normalized=self.analyze(active,exp['radius'])
        close(self.proofs[normalized]['value'],self.proofs[new]['value'])
        noise=sorted(k for k in self.group if active[k]==self.baseline[k]and archived[k]!=active[k])
        which=defaultdict(list)
        for k,v in active.items():
            if self.baseline[k]!=v:which[self.baseline[k],v].append(k)
        groups=[]
        for (_,after),members in sorted(which.items(),key=lambda item:sorted(item[1])):
            x=sorted(members);n=len(x)
            tests=[]
            for lo,hi in mask_sets(n):
                subset=dict(self.baseline)
                for p in x[:lo]:subset[p]=after
                z=(normalized if subset==active else self.analyze(subset))
                tests.append(dict(min_count=lo,max_count=hi,answer=z))
            groups.append(dict(members=x,tests=tests))
            self.payload['groups']+=1;self.payload['representatives']+=len(tests)
            self.payload['subsets']+=2**n-1
        self.payload['events'].append(dict(source=source,edge=edge,whole=new,canonical=normalized,patch=job['case'],noise=noise,families=groups))
    def bundle(self):
        return dict(**self.payload,outcomes=self.proofs,certificates=self.lp.evidence,coordinates=self.lp.V,
                    checked_calls=self.lp.calls,reused=self.lp.reuses,worst=self.lp.max_error)
def run(source,out):
    need(source.resolve()not in out.resolve().parents,'cannot change run')
    raw=(source/'seal.json').read_bytes()
    def doc(name):
        path='docs/'+name+'.json';bytes_=(source/'delivery'/path).read_bytes()
        need(sha(bytes_)==json.loads(raw)['delivery'][path],name)
        return json.loads(bytes_)
    dataset={k:doc(k)for k in ['inventory','enterprise','rules','parameters','responses','intervention']}
    result=dict(schema='consumer-sets/1',seal=sha(raw),program=sha(Path(__file__).read_bytes()),
           status=dataset['responses']['status'],systems={},reason=dataset['responses'].get('reason'))
    patch=prepare(dataset)
    for layer in sorted(dataset['responses']['scopes']):
        instance=Pool(dataset,layer)
        for label,data in sorted(patch.items()):instance.apply(label,data)
        info=result['systems'][layer]=instance.bundle()
        print(source.name,layer,{k:info[k]for k in ('solved','groups','representatives','checked_calls','worst')},flush=True)
    zipdata=gzip.compress(pack(result),compresslevel=6,mtime=0)
    out.parent.mkdir(exist_ok=True,parents=True)
    if out.is_file():need(sha(out.read_bytes())==sha(zipdata),'different result already present')
    else:
        with out.open('xb')as f:f.write(zipdata)
    print(out,len(zipdata),sha(zipdata))
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('consumer_sets.py <sealed run> <result.json.gz>')
    run(*map(Path,sys.argv[1:]))
