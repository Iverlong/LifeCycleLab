"""Compatibility of a measured recipe or a multi-output site with a set of candidate activities.

All vectors have already been reduced to a common reference flow. A point in the
convex hull is an outer relaxation of operating possibilities, never a fitted recipe.
"""
import itertools
import numpy as np
from .contract import finite,require,name,tag
from .polytope import Region,distance


def compatibility(population,reference,*,expected=None):
    """Identify all minimal inconsistent subsets and the cost of restoring compatibility.

    Exact positive targets give each coordinate its own relative error scale.
    Explicit absolute tolerances are permitted for a zero target. Repeated
    columns retain all ids and cannot change the answer by changing multiplicity.
    """
    names=sorted(reference)
    require(names and population,'no testable projection')
    for key in names:
        t=reference[key];q=finite(t['amount'])
        require(q>=0. and finite(t['scale'])>0.,'reference requires nonnegative level and positive scale')
    compressed={};unique={}
    for k,v in sorted(population.items()):
        require(set(v)==set(names),'partial reference vector')
        require(all(finite(a)>=0. for a in v.values()),'negative activity target')
        h=tag('c',v)
        require(unique.setdefault(h,v)==v,'column identity alias')
        compressed.setdefault(h,[]).append(name(k))
    labels=sorted(unique);zero=np.zeros(len(labels));ones=np.ones(len(labels))
    matrix={k:np.array([unique[j][k] for j in labels]) for k in names}
    marginal={}
    for k,row in matrix.items():
        y=reference[k]['amount']
        lo,hi=float(row.min()),float(row.max())
        marginal[k]=dict(low=lo,high=hi,inside=lo<=y<=hi,
                         argmin=labels[int(row.argmin())],argmax=labels[int(row.argmax())])
    def system(subset):
        r=Region(labels)
        r.interval('~sum',ones,1.,1.)
        for k in subset:
            t=reference[k]
            r.interval(k,matrix[k],t['amount'],t['amount'],normal=t['scale'],elastic=t['scale'])
        return r
    errors=[]
    def solution(keys,relax=False):
        handle=tag('set',keys)
        r=system(keys)
        if expected is None:proof=distance(r) if relax else r.solve()
        else:
            proof=expected['distances' if relax else 'feasibility'][handle]['proof']
        if relax:
            require(proof['feasible'],'unrepairable coordinate')
            e=r.elastic();errors.append(e.verify(proof,e.unit('~slack')))
        else:errors.append(r.verify(proof,zero))
        return handle,dict(keys=list(keys),proof=proof)
    # A strict infeasible subset has no feasible supersets. A feasible full
    # witness also covers all of its subsets. In between, enumerate by size.
    full,top=solution(names)
    tests={full:top};conflicts=[];skipped=0
    if not top['proof']['feasible']:
        for size in range(1,len(names)+1):
            for subset in itertools.combinations(names,size):
                if any(set(c).issubset(subset)for c in conflicts):
                    if size!=len(names):skipped+=1
                    continue
                if size==len(names):v=top
                else:
                    h,v=solution(subset);tests[h]=v
                if not v['proof']['feasible']:conflicts.append(list(subset))
    else:skipped=2**len(names)-2
    require(len(tests)+skipped==2**len(names)-1,'unclassified subset')
    costs={};cuts={}
    h,q=solution(names,True);costs[h]=q
    relative=q['proof']['value']
    for omit in names:
        kept=[k for k in names if k!=omit]
        h,z=solution(kept,True)
        costs[h]=z
        diff=relative-z['proof']['value']
        require(diff>=-1.e-7,'nested compatibility violation')
        cuts[omit]=dict(after=z['proof']['value'],gain=max(0.,diff),ref=h,
                        conflict_count=sum(omit in v for v in conflicts))
    order=sorted(names,key=lambda k:(-cuts[k]['gain'],-cuts[k]['conflict_count'],k))
    mixture=q['proof']['solution']
    prediction={k:float(row@[mixture.get(h,0.)for h in labels]) for k,row in matrix.items()}
    result=dict(size=len(population),distinct=len(labels),target=reference,columns=unique,
        membership=compressed,marginal=marginal,joint=top['proof']['feasible'],full=full,
        feasibility=tests,distances=costs,monotone_implications=skipped,minimum_sets=conflicts,
        cuts=cuts,ranking=order,radius=relative,prediction=prediction,
        verified=dict(checks=len(errors),largest=max(errors)))
    if expected is not None:require(result==expected,'reference study changed')
    return result
