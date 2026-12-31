"""Explain inconsistency of grouped readings in a nonnegative linear model.

An optional fact may impose several simultaneous intervals. Fixed facts are
always present. The selected column set can be a single set of activities or
one member of a finite union of sets. No product or industry semantics here.
"""
import math
import numpy as np
from scipy.optimize import linprog

def need(test,why):
    if not test:raise ValueError(str(why))

def boundaries(bad):
    """Inclusion frontiers of a monotone Boolean cube, bit 1 means present."""
    n=len(bad)
    need(n and n&(n-1)==0 and not bad[0] and all(type(v)is bool for v in bad),'invalid or conflicting fixed constraints')
    full=n-1;cuts=[];maximal=[]
    for i,v in enumerate(bad):
        parents=[i^(1<<j) for j in range(full.bit_length()) if i>>j&1]
        if v:
            if not any(bad[j] for j in parents):cuts.append(i)
        else:
            need(not any(bad[j] for j in parents),'nonmonotone interval set')
            if all(bad[i|(1<<j)]for j in range(full.bit_length())if not i>>j&1):maximal.append(i)
    return dict(inconsistent=cuts,maximal=maximal,recheck=sorted(full^k for k in maximal))

def classify(n,oracle):
    """Propagate a point to every subset, a separating inequality to every superset."""
    need(isinstance(n,int)and 0<=n<=14,'number of groups')
    full=(1<<n)-1;state=[None]*(full+1);trace={}
    def test(i):
        if state[i] is not None:return state[i]
        receipt=oracle(i);fail=receipt['fail'];need(type(fail)is bool,'invalid oracle')
        trace[i]=receipt
        for t,v in enumerate(state):
            if (t&i)==(i if fail else t):
                need(v is None or v==fail,'conflicting certificates')
                state[t]=fail
        return fail
    need(not test(0),'fixed boundary infeasible')
    for k in sorted(range(full+1),key=lambda t:(-t.bit_count(),t)):
        if state[k]is None and test(k):
            for i in range(n):
                if k>>i&1 and test(k^(1<<i)):k^=1<<i
    need(None not in state,'incomplete cube')
    edges=boundaries(state)
    keep=set(edges['inconsistent']+edges['maximal'])
    return dict(**edges,solves=len(trace),proofs={str(k):trace[k] for k in sorted(keep)})

def union(rows,n):
    """Some *single* admissible regime must satisfy all retained facts."""
    need(rows and 0<=n<=14,'domain')
    return boundaries([not any(k&m==k for q in rows for m in q['maximal']) for k in range(1<<n)])

class Incidence:
    """Each record has key, group (None fixed), low, high, normal and column index."""
    def __init__(self,observations,ids,matrix):
        self.obs=observations;self.ids=ids
        self.groups=sorted({r['group'] for r in observations if r['group'] is not None})
        need(all(isinstance(t,str) and t for t in self.groups)and len(self.groups)<=14,'invalid groups')
        need(ids and len(set(ids))==len(ids)and len(observations)==len({v['key']for v in observations}),'labels')
        v=np.asarray(matrix,float)
        need(v.ndim==2 and v.shape[1]==len(ids) and np.isfinite(v).all() and (v>=0).all(),'nonnegative incidence')
        self.values=v;self.bits=[];self.rows=[];A=[];b=[]
        for r in observations:
            j=r['column'];scale=r['normal']
            need(r['high']>=r['low']>=0 and scale>0 and 0<=j<len(v)and
                 all(math.isfinite(r[p]) for p in ('high','low','normal')),'interval')
            self.bits.append(0 if r['group'] is None else 1<<self.groups.index(r['group']))
            self.rows.append(r['key'])
            A.append(v[j]/scale);b.extend([-r['low']/scale,r['high']/scale])
        self.bits=np.array(self.bits,dtype=int)
        self.A=np.array([s*f for f in A for s in (-1.,1.)],float).reshape(-1,len(ids))
        self.b=np.array(b,dtype=float)
        need(np.isfinite(self.A).all()and np.isfinite(self.b).all(),'normalization')

    def solve(self,mask,target=None,sign=1):
        need(0<=mask<(1<<len(self.groups)) and sign in (-1,1),'domain')
        chosen=np.repeat(((self.bits&mask)>0)|(self.bits==0),2)
        A=self.A[chosen];b=self.b[chosen]
        if target is None:
            if not len(b):return dict(fail=False,value=0.,weights={},dual=[],error=0.)
            A=np.column_stack((A,-np.ones(len(b))));cost=np.zeros(A.shape[1]);cost[-1]=1.
        else:
            t=self.obs[self.rows.index(target)]
            need(t['group'] is not None and not (self.bits[self.rows.index(target)]&mask),'active target')
            cost=sign*self.values[t['column']]/t['normal']
        errors=[]
        for alg,pre in [('highs-ds',True),('highs-ds',False),('highs-ipm',True),('highs-ipm',False)]:
            fit=linprog(cost,A_ub=A if len(b) else None,b_ub=b if len(b) else None,method=alg,
                   options={'presolve':pre,'primal_feasibility_tolerance':1.e-9,'dual_feasibility_tolerance':1.e-9})
            if not fit.success:errors.append((alg,int(fit.status)));continue
            x=np.maximum(fit.x,0.);y=np.minimum(fit.ineqlin.marginals,0.)
            error=float(max(0.,np.max(A@x-b,initial=0.),np.max(y@A-cost,initial=0.),abs(x@cost-b@y)))
            value=float(cost@x)
            if error>2.e-9:errors.append((alg,error));continue
            if target is None and 2.e-9<value<2.e-7:errors.append((alg,'unresolved boundary'));continue
            fail=target is None and value>=2.e-7
            if not fail and target is None and np.max(A[:,:-1]@x[:-1]-b,initial=0.)>2.e-9:
                errors.append((alg,'no zero witness'));continue
            return dict(fail=fail,value=value,weights={self.ids[i]:float(x[i])for i in np.flatnonzero(x[:len(self.ids)]>0.)},
                        dual=y.tolist(),error=error)
        raise ArithmeticError((mask,target,sign,errors))
    def diagnose(self,*,ranges=False):
        result=classify(len(self.groups),self.solve)
        result.update(groups=self.groups,columns=len(self.ids))
        if ranges:
            outputs={}
            for r,bit in zip(self.obs,self.bits,strict=True):
                if int(bit).bit_count()!=1 or bit not in result['recheck']:continue
                keep=(1<<len(self.groups))-1-int(bit)
                lo=self.solve(keep,r['key']);hi=self.solve(keep,r['key'],-1)
                lower=r['normal']*lo['value'];upper=-r['normal']*hi['value']
                need(lower<=upper+2.e-8*r['normal'],'reversed bounds')
                outputs[r['key']]=dict(low=lower,high=upper,lower=lo,upper=hi)
            result['ranges']=outputs
        return result
