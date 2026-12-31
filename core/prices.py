"""Optional inverse problem. One consistent price scale rather than revenue-based allocation."""
import numpy as np
from math import fsum
from .contract import finite,require
from .polytope import Region,distance


def attach(region,shares,revenues,ratio):
    require(finite(ratio)>=1.,'invalid spread')
    r=region.extend(['~quantity_per_revenue'])
    total=fsum(q['amount']for q in revenues)
    require(total>0 and all(q['amount']>0 for q in revenues),'invalid sales')
    for value in revenues:
        k=value['key'];v=value['amount']/total
        s=np.r_[shares[k],0.]
        rec=v*r.unit('~quantity_per_revenue')
        if value['relation']=='exact':r.row('sale/'+k+'-',-s+rec,0.)
        else:require(value['relation']=='upper','revenue scope')
        r.row('sale/'+k+'+',s-ratio*rec,0.)
    return r


def pressure(model,revenues,columns,*,caps=(1.,2.,3.,5.,10.,25.),max_ratio=1000.):
    """Bounds are conditional on equal sales and production, exact units and common coverage."""
    members={q['key']for q in revenues}
    if not revenues or len(members)!=len(revenues) or len({v['unit']for v in revenues})!=1:
        return dict(status='no_comparable_revenues')
    if set(columns.values())!=members or not any(v['relation']=='exact'for v in revenues):
        return dict(status='unmatched',missing=sorted(members-set(columns.values())),extra=sorted(set(columns.values())-members))
    r=Region.load(model['matrix'])
    coeff={k:np.array([float(columns.get(j)==k)for j in r.labels])for k in members}
    require(set(columns)==set(r.labels),'unidentified production mass')
    radius=model['radius']
    from .ratio import solve
    direct=solve(r,radius,coeff,revenues)
    threshold=direct.get('minimum_estimate')
    def test(value):
        a=attach(r,coeff,revenues,value)
        p=distance(a)
        margin=radius-p['value']if p['feasible']else None
        # A numerical tolerance must never be added to the policy radius as extra scope.
        allowed=bool(margin is not None and margin>=0 and threshold is not None and value>=threshold)
        return dict(ratio=value,proof=p,allowed_at_radius=allowed,margin=margin)
    trials=[test(cap)for cap in caps]
    lo=hi=None
    if threshold is None or threshold>max_ratio:
        trial=test(max_ratio)
        if not trial['proof']['feasible'] or trial['margin']<0:lo=trial
    else:
        # Report outward challenges apart from the actual fractional optimum.
        if threshold>1.+1.e-7:
            trial=test(max(1.,threshold*(1.-0.001)))
            if not trial['proof']['feasible']or trial['margin']<0:lo=trial
        trial=test(1. if threshold<=1. else min(max_ratio,threshold*(1.+0.001)))
        if trial['allowed_at_radius']:hi=trial
    return dict(status='tested',radius=radius,grid=trials,last_excluded=lo,first_supported=hi,direct=direct,
        rule='Group sales equal output. A common positive quantity per unit of income exists. Each group quantity must lie between this rate times reported net sales and the tested multiple of it. For upper-only income the lower quantity bound is removed. No opening or closing inventory, external supply, related-party or channel corrections are assumed. The ratio is not a price estimate.')


def replay(model,revenues,columns,study):
    if study['status']!='tested':return None
    r=Region.load(model['matrix'])
    coeff={k:np.array([float(columns.get(j)==k)for j in r.labels])for k in set(columns.values())}
    checked=[]
    for v in study['grid']+[study['last_excluded'],study['first_supported']]:
        if not v:continue
        a=attach(r,coeff,revenues,v['ratio']).elastic()
        checked.append(a.verify(v['proof'],a.unit('~slack')))
        threshold=study['direct'].get('minimum_estimate')
        require(v['allowed_at_radius']==bool(v['proof']['feasible']and v['proof']['value']<=model['radius']
               and threshold is not None and v['ratio']>=threshold),'price threshold')
    from .ratio import check
    checked.append(check(r,model['radius'],coeff,revenues,study['direct']))
    return dict(count=len(checked),residual=max(checked))

