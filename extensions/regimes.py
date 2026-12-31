"""Certified envelopes when several activities must share operating levels.

The only inputs are observation bands and column vectors tagged with discrete
settings. Does not know the application, the company, or the original ratings.
"""
import hashlib,math,itertools,json
from collections import defaultdict
import numpy as np
from scipy.optimize import linprog

def need(ok,note):
    if not ok:raise ValueError(str(note))
def packed(v):return json.dumps(v,ensure_ascii=False,sort_keys=True,allow_nan=False,separators=(',',':')).encode()
def sha(v):return hashlib.sha256(v).hexdigest()
def label(mask):return '.'.join(map(str,mask))
def subset(a,b):return all((i&j)==i for i,j in zip(a,b,strict=True))
def single(a):return all(int(m).bit_count()==1 for m in a)
def lattice(axes,bins):
    return sorted(itertools.product(range(1,2**bins),repeat=axes),key=lambda t:(-sum(v.bit_count() for v in t),t))
def parents(s,top):
    for j,u in enumerate(s):
        for i in range(top.bit_length()):
            if not (1<<i)&u:yield (*s[:j],u|(1<<i),*s[j+1:])

def assemble(bands,values):
    lo,hi,normal,scale=np.array([[z[k]for z in bands]for k in ('low','high','normal','elastic')],dtype=float)
    need(np.isfinite([lo,hi,normal,scale]).all() and (hi>=lo).all() and
         (normal>0).all() and (scale>=0).all(),'invalid observation')
    w=values.T/normal[:,None]
    need(np.isfinite(w).all(),'nonfinite columns')
    return np.vstack([-w,w]),np.r_[-lo/normal,hi/normal],-np.tile(scale/normal,2)

class Regions:
    def __init__(self,axes,levels,bands):
        self.axes=axes;self.levels=levels;self.bands=bands
        self.top=2**len(levels)-1
        need(axes and levels and bands and len(set(levels))==len(levels) and
             len(set(axes))==len(axes) and len({k['key'] for k in bands})==len(bands),'coordinates')
        self.bag=defaultdict(dict);self.total=0;self.allpoints=defaultdict(int)
        self.record=defaultdict(set)
    def add(self,identity,point,values):
        need(len(point)==len(self.axes) and
            all(0<=k<len(self.levels) for k in point) and len(values)==len(self.bands),'observation')
        pt=tuple(point)
        need(pt not in self.record[identity],'duplicate activity setting')
        self.record[identity].add(pt)
        v=tuple(map(float,values))
        self.bag[v].setdefault(pt,identity)
        self.total+=1;self.allpoints[pt]+=1
    def compile(self):
        need(self.bag,'empty domain')
        self.values=sorted(self.bag)
        self.A,self.b,self.e=assemble(self.bands,np.array(self.values))
        self.codes={};self.choices={};self.catalog={}
        for v in self.values:
            tag=sha(packed(v))[:24]
            need(tag not in self.codes,'hash collision')
            self.codes[tag]=len(self.codes)
            self.choices[tag]=sorted(self.bag[v].items())
        self.tags=list(self.codes)
        self.lookup={p:np.zeros(len(self.values),bool) for p in self.allpoints}
        for j,tag in enumerate(self.tags):
            for pt,origin in self.choices[tag]:self.lookup[pt][j]=True
        self.problems={};self.saved=0;self.asked=0
    def indices(self,mask):
        options=[p for p in self.lookup if all((1<<k)&v for k,v in zip(p,mask,strict=True))]
        if not options:return np.array([],dtype=int),0
        idx=np.flatnonzero(np.logical_or.reduce([self.lookup[p]for p in options]))
        return idx,sum(self.allpoints[p]for p in options)
    def check(self,ids,q):
        # Dual lower bound applies to every admitted column, including unused ones.
        y=np.array(q['dual']);v=q['minimum']
        primal=q['weights']
        if not set(primal)<=self.codes.keys():return math.inf
        keys=np.array([self.codes[key]for key in primal],int)
        if not np.isin(keys,ids).all():return math.inf
        x=np.array(list(primal.values()))
        err=max(-v,-float(x.min(initial=0.)),float(y.max(initial=0.)),
             float(np.max(self.A[:,keys]@x+self.e*v-self.b)),
             float(np.max(y@self.A[:,ids])),float(y@self.e-1.),abs(float(y@self.b)-v),0.)
        return err
    def solve(self,ids,priors):
        signature=sha(np.asarray(ids,dtype='<i8').tobytes())
        if signature in self.problems:
            self.saved+=1
            return self.problems[signature]
        for p in priors:
            if p is not None and self.check(ids,p)<=2.e-9:
                self.problems[signature]=p;self.saved+=1
                return p
        errors=[]
        for method,pre in [('highs-ds',False),('highs-ds',True),('highs-ipm',False),('highs-ipm',True)]:
            self.asked+=1
            opt={'presolve':pre,'primal_feasibility_tolerance':1.e-9,'dual_feasibility_tolerance':1.e-9}
            result=linprog(np.r_[np.zeros(len(ids)),1.],A_ub=np.column_stack((self.A[:,ids],self.e)),
                         b_ub=self.b,bounds=(0,None),method=method,options=opt)
            if not result.success:errors.append(str(result.status));continue
            w={self.tags[int(idx)]:float(t)for idx,t in zip(ids,result.x[:-1])if t>0}
            q=dict(minimum=float(result.x[-1]),dual=result.ineqlin.marginals.tolist(),weights=w)
            err=self.check(ids,q)
            if err<=2.e-9:
                self.problems[signature]=q;return q
            errors.append(err)
        raise ArithmeticError(('uncertified operating region',errors))
    def investigate(self):
        self.compile();answers={};proofs={};regions={}
        sets=lattice(len(self.axes),len(self.levels))
        minimums=set();exact=[];worst=0.
        for s in sets:
            idx,count=self.indices(s)
            if not count:
                regions[label(s)]=dict(count=0,state='empty')
                continue
            bigger=[answers[t]for t in parents(s,self.top) if t in answers]
            ans=self.solve(idx,bigger);answers[s]=ans
            gap=self.check(idx,ans);need(gap<=2.e-9,'certificate')
            worst=max(worst,gap)
            need(all(ans['minimum']+5.e-9>=v['minimum'] for v in bigger),'nonmonotone')
            v=ans['minimum']
            if v<=2.e-9:
                z={**ans,'minimum':0.}
                status='compatible'if self.check(idx,z)<=2.e-9 else 'unresolved'
            elif v>4.e-9:status='incompatible'
            else:status='unresolved'
            if status=='compatible':exact.append(s)
            token=sha(packed(ans))[:24]
            need(proofs.setdefault(token,ans)==ans,'token collision')
            witness={}
            for key in ans['weights']:
                pos,origin=next((p,t) for p,t in self.choices[key]if all((1<<j)&m for j,m in zip(p,s)))
                witness[key]=[origin,list(pos)]
                self.catalog[key]=self.values[self.codes[key]]
            regions[label(s)]=dict(state=status,minimum=v,count=count,unique=len(idx),proof=token,witness=witness)
        for s in reversed(exact):
            if not any(subset(t,s)for t in minimums):minimums.add(s)
        fixed=[s for s in answers if single(s)]
        best=lambda keys:min(keys,key=lambda v:(answers[v]['minimum'],v))
        by_axis={}
        for j,k in enumerate(self.axes):
            fixed_on_j=[s for s in answers if s[j].bit_count()==1 and
                        all(q==self.top for i,q in enumerate(s) if i!=j)]
            near=best(fixed_on_j)
            by_axis[k]=dict(best=label(near),minimum=answers[near]['minimum'],
               feasible=[label(t) for t in sorted(fixed_on_j)if t in exact],
               unknown=[label(t)for t in fixed_on_j if regions[label(t)]['state']=='unresolved'])
        return dict(count=self.total,rows=self.bands,records=regions,certificates=proofs,
             values=self.catalog,variables=len(self.values),lp_calls=self.asked,shared_proofs=self.saved,error=worst,
             minimal=[label(t)for t in sorted(minimums)],full=label(sets[0]),best_fixed=label(best(fixed)),
             fixed_possible=sum(single(s)for s in exact),fixed_count=len(fixed),axes=by_axis,
             unresolved=sum(t['state']=='unresolved'for t in regions.values()))
