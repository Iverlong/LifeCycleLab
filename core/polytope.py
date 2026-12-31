"""Nonnegative, scaled linear programs with independently replayable alternatives.
Rows are A x <= b. Every minimum carries primal/dual vectors or a Farkas certificate.
"""
from __future__ import annotations
from math import fsum
import numpy as np
from scipy.optimize import linprog
from .contract import finite,name,require,digest,ContractError

TOL=3.e-7
OPTIONS={'primal_feasibility_tolerance':1.e-9,'dual_feasibility_tolerance':1.e-9}


def pack(v,keys):
    return {k:float(z)for k,z in zip(keys,v)if z!=0.}


def unpack(d,keys):
    require(set(d)<=set(keys),'unknown certificate key')
    return np.array([finite(d.get(k,0.))for k in keys])


class Region:
    def __init__(self,labels):
        self.labels=list(labels)
        self.n=len(self.labels)
        require(self.n>0 and len(set(map(name,self.labels)))==self.n,'duplicate or empty columns')
        self.index={k:i for i,k in enumerate(self.labels)}
        self.rows=[];self.rhs=[];self.keys=[];self.relax=[];self._prepared=None
    def unit(self,label):
        v=np.zeros(self.n);v[self.index[label]]=1.
        return v
    def row(self,key,coef,limit,*,normal=1.,elastic=0.):
        require(name(key)not in self.keys,'repeated row '+key)
        c=np.asarray(coef,dtype=float)
        require(c.shape==(self.n,) and np.all(np.isfinite(c)),'invalid row '+key)
        require(finite(normal)>0 and finite(elastic)>=0,'bad scaling')
        self.keys.append(key);self.rows.append(c/normal);self.rhs.append(finite(limit)/normal)
        self.relax.append(elastic/normal);self._prepared=None
    def interval(self,key,c,lo,hi,**options):
        if lo is not None and hi is not None:require(lo<=hi,'crossed bounds '+key)
        require(lo is not None or hi is not None,'empty row '+key)
        if lo is not None:self.row(key+'-',-np.asarray(c),-lo,**options)
        if hi is not None:self.row(key+'+',c,hi,**options)
    def array(self):
        require(len(self.keys)>0,'unconstrained experiment')
        if self._prepared is None:self._prepared=(np.stack(self.rows),np.asarray(self.rhs,dtype=float))
        return self._prepared
    def export(self):
        return dict(labels=self.labels,rows=self.keys,rhs=self.rhs,elastic=self.relax,
                    matrix=[row.tolist()for row in self.rows])
    @classmethod
    def load(cls,q):
        r=cls(q['labels'])
        for k,c,b,e in zip(q['rows'],q['matrix'],q['rhs'],q['elastic'],strict=True):
            r.row(k,c,b,elastic=e)
        return r
    def extend(self,columns=(),drop=()):
        r=Region([*self.labels,*columns])
        for k,a,b,e in zip(self.keys,self.rows,self.rhs,self.relax):
            if k not in drop:r.row(k,np.r_[a,np.zeros(len(columns))],b,elastic=e)
        return r
    def elastic(self):
        """The extra variable is the maximum relative row relaxation on the declared scale."""
        r=Region(self.labels+['~slack'])
        for k,a,b,e in zip(self.keys,self.rows,self.rhs,self.relax):r.row(k,np.r_[a,-e],b)
        return r
    def verify(self,proof,objective,*,tol=TOL):
        a,b=self.array();c=np.asarray(objective,dtype=float)
        require(np.all(np.isfinite(c)) and c.shape==(self.n,),'objective')
        y=unpack(proof['dual'],self.keys)
        errs=[float(max(y))]
        if proof['feasible']:
            x=unpack(proof['solution'],self.labels)
            v=finite(proof['value']);scale=max(1.,abs(v))
            errs.extend([-float(min(x)),float(max(a@x-b)),float(max(a.T@y-c)),
                    abs(float(c@x)-v)/scale,abs(float(b@y)-v)/scale])
        else:
            errs.extend([float(max(a.T@y)),1.-float(b@y)])
        residual=max(0.,*errs)
        require(residual<=tol,'invalid LP certificate '+str(residual))
        return residual
    def solve(self,c=None):
        a,b=self.array()
        if c is None:c=np.zeros(self.n)
        c=np.asarray(c,dtype=float)
        require(np.all(np.isfinite(c))and c.shape==(self.n,),'objective')
        # Only a checked witness can justify a conclusion. Alternate algorithms see
        # the same rows and tolerances. Reducing exact duplicate columns preserves
        # the cone, objective, and every dual inequality. Re-expand before checking.
        plan=(('highs',True),('highs-ds',False),('highs-ipm',False))
        attempts=[];failure=[];proofs=[]
        for compact in (False,True):
            if compact:
                _,first=np.unique(np.vstack((a,c)).T,axis=0,return_index=True)
                if len(first)==self.n:break
                first=np.sort(first)
                matrix=a[:,first];target=c[first]
            else:
                matrix=a;target=c
            for mode,pre in plan:
                h=linprog(target,A_ub=matrix,b_ub=b,method=mode,options=dict(OPTIONS,presolve=pre))
                status=int(h.status)
                attempts.append(dict(method=mode,presolve=pre,status=status,columns=len(target)))
                if status==2:
                    break
                if not h.success:
                    failure.append(str(h.message));continue
                x=h.x
                if compact:
                    x=np.zeros(self.n);x[first]=h.x
                proof=dict(feasible=True,value=float(c@x),solution=pack(x,self.labels),
                           dual=pack(h.ineqlin.marginals,self.keys))
                try:proof['residual']=self.verify(proof,c,tol=5.e-8)
                except ContractError as exc:
                    failure.append(str(exc));continue
                if len(attempts)>1:proof['retries']=attempts
                return proof
            if attempts[-1]['status']==2:break
        # A solver can return an unknown status even for a separated system.
        # Independently search the alternative cone, irrespective of status.
        # Neither an inconclusive result nor an unbounded objective is a finding.
        for mode,pre in plan:
            h=linprog(np.ones(len(b)),A_ub=np.vstack([-a.T,b]),
                        b_ub=np.r_[np.zeros(self.n),-1.],method=mode,options=dict(OPTIONS,presolve=pre))
            proofs.append(dict(method=mode,presolve=pre,status=int(h.status)))
            if not h.success:
                failure.append(str(h.message));continue
            witness=dict(feasible=False,dual=pack(-h.x,self.keys))
            try:witness['residual']=self.verify(witness,c,tol=5.e-8)
            except ContractError as exc:
                failure.append(str(exc));continue
            if len(attempts)>1:witness['retries']=attempts
            if len(proofs)>1 or attempts[-1]['status']!=2:
                witness['alternative']=dict(method=mode,presolve=pre,attempts=proofs)
            return witness
        raise ContractError('LP not certified after independent attempts. '+' / '.join(failure[:4]))


def distance(r):
    w=r.elastic()
    return w.solve(w.unit('~slack'))


def ablate(r,groups):
    """Minimize each group's mass. Independently ban it and re-solve the full coupled system.
    If infeasible, quantify the extra relative error required. A global conflict is never a necessity finding.
    """
    full=r.solve()
    baseline=distance(r)
    require(baseline['feasible'],'unrepairable structural inconsistency')
    levels={};aliases={};scores={}
    for label,ids in sorted(groups.items()):
        selected=sorted(set(ids))
        require(selected and set(selected)<=set(r.labels),'unresolved group '+label)
        key=digest(selected)
        if key in aliases:
            levels[label]=dict(same_as=aliases[key])
            scores[label]=dict(scores[aliases[key]])
            continue
        aliases[key]=label
        mask=np.zeros(r.n);mask[[r.index[j]for j in selected]]=1.
        removed=r.extend()
        removed.row('~off',mask,0.)
        if full['feasible']:
            proof=removed.solve()
        else:
            # A separating inequality is unchanged by adding the deletion row.
            # Carry the old multipliers with a zero coefficient for the new row.
            proof=dict(feasible=False,dual=dict(full['dual']),inherited='unrestricted')
            proof['residual']=removed.verify(proof,np.zeros(r.n),tol=5.e-8)
        v=dict(deleted=proof)
        if proof['feasible']:
            require(full['feasible'],'non-monotone deletion')
            # Nonnegative mass and the deletion witness certify a sharp lower bound of zero.
            minimum=0.;relax=0.
        else:
            if full['feasible']:
                v['min_mass']=r.solve(mask)
                minimum=v['min_mass']['value']
            else:minimum=None
            v['repair']=distance(removed)
            relax=v['repair'].get('value')
        scores[label]=dict(needed=bool(full['feasible']and not proof['feasible']),
                          min_fraction=minimum,removed_error=relax,
                          incremental_error=(None if relax is None else max(0.,relax-baseline['value'])))
        levels[label]=v
    def priority(k):
        x=scores[k]
        return (not x['needed'],x['incremental_error'] is not None,
                 -(x['incremental_error'] or 0.),-(x['min_fraction']or 0.),k)
    return dict(original=full,repair=baseline,levels=levels,scores=scores,ranking=sorted(scores,key=priority),
                solved=len(aliases),requested=len(groups))


def check_deletions(r,groups,report):
    require(set(groups)==set(report['levels'])==set(report['scores']),'omitted groups')
    zero=np.zeros(r.n);errors=[r.verify(report['original'],zero)]
    t=r.elastic();errors.append(t.verify(report['repair'],t.unit('~slack')))
    for k,g in groups.items():
        v=report['levels'][k]
        if 'same_as'in v:
            other=v['same_as']
            require(set(g)==set(groups[other]),'wrong alias')
            v=report['levels'][other]
        mask=np.array([float(s in g)for s in r.labels])
        w=r.extend();w.row('~off',mask,0.)
        errors.append(w.verify(v['deleted'],zero))
        possible=v['deleted']['feasible'];item=report['scores'][k]
        needed=report['original']['feasible'] and not possible
        require(item['needed']==needed,'necessity disagreement')
        minimum=0. if possible else None;cost=0.
        if needed:
            errors.append(r.verify(v['min_mass'],mask));minimum=v['min_mass']['value']
        if not possible:
            u=w.elastic();errors.append(u.verify(v['repair'],u.unit('~slack')))
            cost=v['repair'].get('value')
        difference=None if cost is None else max(0.,cost-report['repair']['value'])
        require(item['min_fraction']==minimum and item['removed_error']==cost and
                item['incremental_error']==difference,'incorrect effect')
    return dict(proofs=len(errors),worst=max(errors))

