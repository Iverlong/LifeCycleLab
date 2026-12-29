"""Adversarial comparisons at the same provider intensities, with concrete witnesses."""
from collections import defaultdict
from itertools import combinations,product
from math import fsum,isclose
from .contract import require,tag


def difference(a,b):
    return {k:a.get(k,0.)-b.get(k,0.) for k in sorted(a.keys()|b.keys())if a.get(k,0.)!=b.get(k,0.)}


def box(coeff,factors,orientation=1,keep=False):
    """1 minimizes and -1 maximizes a single affine contrast over a closed factor box."""
    terms=[];point={}
    for k,q in coeff.items():
        f=factors[k]['values']
        v=f[0 if q*orientation>0 else 2]
        if keep and q:point[k]=v
        terms.append(q*v)
    v=fsum(terms)
    return (v,point) if keep else v


def by_service(case):
    out={}
    for t in case['terms']:
        a=out.setdefault(t['service'],{})
        a[t['source']]=a.get(t['source'],0.)+t['quantity']/case['equivalent']
    return out


def witness(q,values,book):
    return fsum(v*values.get(k,book[k]['values'][1])for k,v in q.items())


def priorities(cases,book):
    """Exact max regret for pursuing one service while another could contribute more."""
    base,=[x for x in cases if x['reference']]
    services=sorted(set().union(*(c['services']for c in cases)))
    champion={};seen=defaultdict(list);worst={};fixed={}
    for x in cases:
        shares=by_service(x)
        chief=max(sorted(x['services']),key=x['services'].get)
        seen[chief].append(x['case'])
        for i in services:
            A=shares.get(i,{})
            for j,B in shares.items():
                d=difference(B,A)
                gap=box(d,book,-1)
                if i not in worst or gap>worst[i]['gap']:
                    g,corner=box(d,book,-1,True)
                    a=witness(A,corner,book);b=witness(B,corner,book)
                    require(isclose(b-a,g,abs_tol=1.e-10),'contrast did not replay')
                    worst[i]=dict(gap=g,case=x['case'],other=j,values=corner,chosen=a,alternative=b)
                if i==chief and j!=i:
                    champion[x['case']]=min(champion.get(x['case'],float('inf')),-gap)
                if x['reference'] and j!=i:
                    fixed[i]=min(fixed.get(i,float('inf')),-gap)
    leader=max(sorted(base['services']),key=base['services'].get)
    cautious=min(services,key=lambda k:(worst[k]['gap'],k))
    stable=bool(len(seen)==1 and all(v>1.e-12 for v in champion.values()))
    return dict(reference=leader,reference_margin=fixed.get(leader),services=services,choices=worst,
               minimax=cautious,stable=stable,leaders=dict(seen),evaluated=len(cases),
               tested_terms=sum(len(x['terms'])for x in cases))


def common_scale(case):
    return {k:v/case['equivalent']for k,v in case['coefficients'].items()}


def compare(left,right,factors):
    a,=[x for x in left if x['reference']];b,=[x for x in right if x['reference']]
    require(a['equivalent_unit']==b['equivalent_unit'] and a['indicator']==b['indicator'],'comparison mismatch')
    snapshots={x['case']:common_scale(x)for x in left+right}
    def record(x,y,d,side):
        v,z=box(d,factors,side,True)
        p=witness(snapshots[x['case']],z,factors);q=witness(snapshots[y['case']],z,factors)
        require(isclose(v,p-q,abs_tol=1.e-10),'witness score mismatch')
        return dict(value=v,left=x['case'],right=y['case'],point=z,impacts=[p,q])
    rect={};tied={};count=0
    for x,y in product(left,right):
        d=difference(snapshots[x['case']],snapshots[y['case']])
        alias=x['point']==y['point']
        if alias:count+=1
        for side,which in ((1,'min'),(-1,'max')):
            v=box(d,factors,side)
            for obj in ([rect,tied] if alias else [rect]):
                if which not in obj or v*side<obj[which]['value']*side:
                    obj[which]=record(x,y,d,side)
    center=difference(snapshots[a['case']],snapshots[b['case']])
    # Where does a single factor cross zero if all other factors stay central?
    delta=a['intensity']-b['intensity']
    alone={k:factors[k]['values'][1]-delta/q for k,q in center.items()if abs(q)>1.e-14
           and factors[k]['values'][0]<=factors[k]['values'][1]-delta/q<=factors[k]['values'][2]}
    def result(z):
        if not z:return None
        lo=z['min']['value'];hi=z['max']['value']
        return dict(**z,reversible=bool(lo< -1.e-12 and hi>1.e-12),
                    strict='left' if hi< -1.e-12 else 'right' if lo>1.e-12 else None)
    c={m:record(a,b,center,s)for s,m in [(1,'min'),(-1,'max')]}
    return dict(left=a['product'],right=b['product'],unit=a['equivalent_unit'],central=delta,
           common_factors=result(c),one_at_time_ties=alone,same_switches=result(tied),
           same_points=count,independent=result(rect),cartesian_points=len(left)*len(right))


def challenge(items,bundles,library):
    groups=defaultdict(list);rows={};pairs={}
    for key in sorted(bundles):
        i=items[key];cases=bundles[key]
        require(cases and all(x['product']==key and x['equivalent_unit']==i.equivalent_unit and
            x['indicator']==library.indicator and x['equivalent']==i.equivalent for x in cases),'inconsistent member')
        groups[(i.comparable,i.equivalent_unit)].append(key)
        rows[key]=priorities(cases,library.factors)
    for members in groups.values():
        for a,b in combinations(members,2):
            pairs[tag('pair',a,b)]=compare(bundles[a],bundles[b],library.factors)
    return dict(products=rows,pairs=pairs,sets=list(groups.values()),
        analysis='Shared factors have one value in each comparison. The reference, synchronized switches and unconstrained combinations are different admissible sets. '
            'Extremes are exact within the registered linear factor box at fixed activity points. They are conditional stress tests, not confidence intervals or claims of physical attainability.')

