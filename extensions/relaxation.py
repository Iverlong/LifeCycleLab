"""Threshold sensitivity of necessary production groups.

Read-only extension for a sealed nonnegative LP in the form
    min c' x  subject to  Ax <= b + r e, x >= 0, e >= 0.
The same uncertain meter budget r is used for nested sets of columns.
A primal interpolation and a dual envelope bound the entire interval
between successive evaluations, not just the displayed grid.
"""
import argparse,math,json,hashlib
from pathlib import Path
from collections import defaultdict,Counter
import numpy as np
from scipy.optimize import linprog

def require(ok,msg):
    if not ok:raise ValueError(msg)
def read(f):return json.loads(Path(f).read_bytes())
def sha(f):return hashlib.sha256(Path(f).read_bytes()).hexdigest()
def identity(x):return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'))
def dot(a,b):return math.fsum(x*y for x,y in zip(a,b,strict=True))
def sparse(labels,values):return {k:float(v)for k,v in zip(labels,values,strict=True)if v!=0.}
def matches(a,b):return math.isclose(a,b,abs_tol=1.e-10,rel_tol=1.e-10)

def cover(a,b):
    """Maximum vertical distance from a primal chord to two supporting lines
    and the unconditional zero lower bound. Test every intersection.
    """
    L=a['r'];R=b['r'];require(R>L,'empty segment')
    lines=[(s['base'],s['slope'])for s in (a,b)]+[(0.,0.)];pts={L,R}
    for i,(x,y)in enumerate(lines):
        for u,v in lines[:i]:
            if v!=y:
                t=(x-u)/(v-y)
                if L<t<R:pts.add(t)
    def gap(x):
        h=(x-L)/(R-L)
        return (1-h)*a['value']+h*b['value']-max(d+m*x for d,m in lines)
    return max((gap(r),r)for r in pts)

class Program:
    def __init__(self,model):
        self.M=model
        self.labels=model['labels'];self.rows=model['rows']
        self.A=np.array(model['matrix'],float);self.b=np.asarray(model['rhs'],float);self.e=np.asarray(model['elastic'],float)
        self.n=len(self.labels);self.index={k:i for i,k in enumerate(self.labels)}
        require(len(self.index)==self.n>0 and len(set(self.rows))==len(self.rows),'repeated coordinate')
        require(self.A.shape==(len(self.rows),self.n)and self.b.shape==self.e.shape==(len(self.rows),),'dimensions')
        require(np.all(self.e>=0.)and all(np.all(np.isfinite(x))for x in (self.A,self.b,self.e)),'bad data')
        # Identical columns may use the cheaper entry for each objective.
        _,first,rev=np.unique(self.A.T,axis=0,return_index=True,return_inverse=True)
        self.first=first;self.rev=np.ravel(rev);self.B=self.A[:,first]
        self.calls=0;self.worst=0.
    def objective(self,names):
        idx=[self.index[n]for n in names]
        require(len(idx)==len(set(idx)) and len(idx)>0,'empty or duplicated set')
        c=np.zeros(self.n);c[idx]=1.
        collapsed=np.copy(self.first)
        keep=np.flatnonzero(c==0.)
        collapsed[self.rev[keep]]=keep
        return c,collapsed
    def point(self,c,cols,r):
        rhs=self.b+r*self.e
        self.calls+=1
        options={'primal_feasibility_tolerance':1.e-9,'dual_feasibility_tolerance':1.e-9}
        failures=[]
        for method,pre in [('highs-ds',True),('highs-ds',False),('highs-ipm',True),('highs-ipm',False)]:
            res=linprog(c[cols],A_ub=self.B,b_ub=rhs,bounds=(0,None),method=method,options=dict(options,presolve=pre))
            if not res.success:
                failures.append([method,int(res.status)]);continue
            y=np.minimum(np.asarray(res.ineqlin.marginals),0.)
            x=np.zeros(self.n);x[cols]=np.maximum(res.x,0.)
            v=float(c@x)
            err=max(0.,float(np.max(self.A@x-rhs)),float(np.max(self.A.T@y-c)),abs(v-dot(rhs,y)))
            if err>1.e-8:
                failures.append([method,err]);continue
            self.worst=max(self.worst,err)
            return dict(r=float(r),value=v,base=dot(self.b,y),slope=dot(self.e,y),
                primal=sparse(self.labels,x),dual=sparse(self.rows,y),error=err)
        raise ValueError(f'LP could not be certified at {r} {failures}')
    def curve(self,target,knots,epsilon=5.e-8):
        c,cols=self.objective(target)
        values=sorted(set(float(x) for x in knots))
        require(values and values[0]>=0 and math.isfinite(values[-1]),'invalid domain')
        nodes={x:self.point(c,cols,x)for x in values}
        agenda=list(zip(values,values[1:]))
        while agenda:
            l,r=agenda.pop()
            gap,t=cover(nodes[l],nodes[r])
            if gap<=epsilon:continue
            require(l<t<r and t not in nodes and len(nodes)<4096,'unresolved support intersection')
            nodes[t]=self.point(c,cols,t)
            agenda.extend([(l,t),(t,r)])
        ordered=[nodes[r]for r in sorted(nodes)]
        require(all(x['value']>=y['value']-epsilon for x,y in zip(ordered,ordered[1:])),'nonmonotone')
        gaps=[max(0.,cover(x,y)[0])for x,y in zip(ordered,ordered[1:])]
        return dict(points=ordered,segments=len(gaps),max_gap=max(gaps,default=0.))

def project(f,s):
    """Check that s selects columns of f without changing the measured domain."""
    keys=['rhs','elastic','rows']
    if not all(f[k]==s[k]for k in keys):return False
    refs={n:j for j,n in enumerate(f['labels'])}
    if not s['labels']or not set(s['labels'])<set(f['labels']):return False
    return all([a[refs[n]]for n in s['labels']]==b for a,b in zip(f['matrix'],s['matrix'],strict=True))

def families(blocks):
    groups=defaultdict(list)
    for k,b in blocks.items():
        if 'proof'not in b:continue
        p=b['proof'];m=p['matrix']
        groups[identity([p['shape'],p['bands'],m['rows'],m['rhs'],m['elastic']])].append(k)
    pairs=[];shared={}
    for members in groups.values():
        for j in members:
            p=blocks[j]['proof']
            shared[j]=max(blocks[k]['proof']['radius']for k in members)
            for h in members:
                if project(p['matrix'],blocks[h]['proof']['matrix']):pairs.append((j,h))
    return pairs,shared

def trace(p,common,cap=1.):
    minimum=p['exact']['repair']['value'];start=p['radius']
    require(0<=minimum<=start<=common<=cap and not p['aux'],'unsupported domain')
    model=Program(p['matrix']);rec={};curves={};seen={};counts=Counter()
    # Only groups that intersect a minimum-error witness can have a positive
    # lower bound. All other groups are certified zero by the same witness
    # on the entire larger interval. Never filter by business name or sector.
    solution=p['exact']['repair']['solution']
    support={k for k,v in solution.items()if v>0. and k in model.index}
    scores=(p['corridor']or p['exact'])['scores']
    for g,ids in sorted(p['groups'].items()):
        unique=frozenset(ids)
        require(len(unique)==len(ids)>0 and unique<=model.index.keys(),'group membership')
        exit_radius=p['exact']['scores'][g]['removed_error']
        if unique==model.index.keys():
            require(exit_radius is None,'unexpected total support')
            tag='entire_set';curve=None;a=h=l=None
        elif support.isdisjoint(unique):
            require(exit_radius is not None and exit_radius<=minimum+2.e-8,'bad support explanation')
            tag='zero_by_witness';curve=None;a=h=l=0.
        else:
            require(exit_radius is not None and exit_radius>=minimum-2.e-8,'nonmonotone deletion')
            stop=min(cap,max(exit_radius,common))
            if unique not in seen:
                knots=[minimum,start,common,stop]
                if minimum<=exit_radius<=stop:knots.append(exit_radius)
                curves[g]=model.curve(ids,knots)
                seen[unique]=g
            curve=seen[unique]
            points=curves[curve]['points'];d={node['r']:node['value']for node in points}
            l=d[minimum];a=d[start];h=d[common]
            if exit_radius<=cap:require(points[-1]['value']<=1.e-7,'exit not attained')
            tag='curve'
        if a is not None:
            scaled=scores[g]['min_fraction']
            require(abs(a-scaled)<=1.e-7,'different from frozen lower bound')
        rec[g]=dict(kind=tag,curve=curve,exit_radius=exit_radius,at_original=a,at_common=h,at_minimum=l)
        counts[tag]+=1
    return dict(minimum=minimum,original=start,common=common,cap=cap,scale=p['shape']['scale'],unit=p['shape']['unit'],
        groups=rec,curves=curves,summary=dict(counts),calls=model.calls,worst=model.worst,
        columns=model.n,distinct=model.B.shape[1])

def compare(f,s,x,y):
    ix={identity(a):k for k,a in f['descriptions'].items()}
    iy={identity(a):k for k,a in s['descriptions'].items()}
    require(iy.keys()<=ix.keys(),'unknown group in subset')
    keys=set(s['matrix']['labels'])
    pairs=[]
    for desc,g in sorted(ix.items()):
        u=set(f['groups'][g])
        h=iy.get(desc)
        require(u&keys==(set(s['groups'][h])if h else set()),'not a projected group')
        full=x['groups'][g];part=y['groups'].get(h)
        if full['kind']=='entire_set':continue
        a=full['at_original'];b=full['at_common']
        if not h:require(b<1.e-7,'absent group has a positive lower bound')
        if part and part['kind']=='entire_set':continue
        t=part['at_common']if part else 0.
        require(t+1.e-7>=b and a+1.e-7>=b,'nonmonotone domain change')
        if max(a,b,t)>1.e-10:
            pairs.append(dict(description=json.loads(desc),broad=g,narrow=h,original=a,shared=b,subset=t))
    return pairs

def calculate(path):
    seal=read(path/'seal.json');doc=path/'delivery/docs/enterprise.json'
    require(sha(doc)==seal['delivery']['docs/enterprise.json'],'changed joint matrix')
    obj=read(doc);blocks=obj.get('blocks',{})
    nested,shared=families(blocks)
    out=dict(schema='envelope/1',name=path.name,seal=sha(path/'seal.json'),source=sha(doc),tool=sha(Path(__file__)),
      status=obj.get('status'),no_comparison_reason=obj.get('reason'),profiles={},comparisons=[])
    for k,r in shared.items():
        v=trace(blocks[k]['proof'],r)
        out['profiles'][k]=v
        print(path.name,k,v['summary'],'profiles',len(v['curves']),'calls',v['calls'],'worst',v['worst'],flush=True)
    for a,b in nested:
        f,s=[blocks[k]['proof']for k in (a,b)]
        x,y=[out['profiles'][k]for k in (a,b)]
        data=compare(f,s,x,y)
        out['comparisons'].append(dict(broad=a,narrow=b,common=x['common'],rows=data))
        print('shared radius',x['common'],len(data),'informative comparisons',flush=True)
    if not shared:print(path.name,'no comparable matrix',flush=True)
    return out

if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runs',type=Path,nargs='+')
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    for path in args.runs:
        out=calculate(path)
        if args.out:
            args.out.mkdir(exist_ok=True,parents=True)
            dest=args.out/(path.name+'.json')
            if dest.exists():require(read(dest)==out,'output changed, choose a new folder')
            else:
                with dest.open('x',encoding='utf8')as f:json.dump(out,f,ensure_ascii=False,allow_nan=False,separators=(',',':'))
