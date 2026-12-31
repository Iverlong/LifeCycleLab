"""Linear fractional transformation for group-level price ratio tests.

Use a certificate for the minimum itself. A display interval is rounded outwards,
never obtained by comparing an optimizer's feasibility tolerance to a target error.
"""
import math,numpy as np
from .contract import finite,require
from .polytope import Region,unpack


def formulation(region,elastic_room,shares,revenues):
    T=region.n
    variables=region.labels+['~inverse','~ratio']
    out=Region(variables)
    require(elastic_room>=0 and revenues,'invalid comparison domain')
    for key,row,b,rate in zip(region.keys,region.rows,region.rhs,region.relax):
        out.row(key,np.r_[row,-(b+rate*elastic_room),0.],0.)
    total=math.fsum(q['amount']for q in revenues)
    require(total>0 and set(x['key']for x in revenues)==set(shares),'unmatched scope')
    for x in revenues:
        k=x['key'];fraction=x['amount']/total
        require(fraction>0 and x['relation']in ('exact','upper'),'unusable observation')
        coef=np.r_[shares[k],0.,0.]
        if x['relation']=='exact':out.row('required/'+k,-coef,-fraction)
        out.row('permitted/'+k,coef-fraction*out.unit('~ratio'),0.)
    out.row('floor',-out.unit('~ratio'),-1.)
    return out


def check(region,room,shares,revenue,answer):
    form=formulation(region,room,shares,revenue)
    q=answer['proof']
    worst=form.verify(q,form.unit('~ratio'))
    if not q['feasible']:
        require(answer['status']=='no_finite_candidate','incorrect transformed feasibility')
        return worst
    r=q['value']
    x=unpack(q['solution'],form.labels)
    require(x[-2]>0 and abs(r-x[-1])<1.e-7,'invalid normalization')
    t=1./x[-2]
    y=x[:-2]*t
    matrix,right=region.array()
    err=float(max(0.,max(matrix@y-right-room*np.array(region.relax)),-min(y)))
    total=math.fsum(q['amount']for q in revenue)
    for g in revenue:
        k=g['key'];amount=float(shares[k]@y)
        p=t*g['amount']/total
        err=max(err,amount-r*p,0. if g['relation']=='upper'else p-amount)
    require(err<5.e-8 and abs(r-answer['minimum_estimate'])<1.e-9,'inverse price violation')
    return max(worst,err)


def solve(region,room,shares,revenue):
    locked=formulation(region,room,shares,revenue)
    p=locked.solve(locked.unit('~ratio'))
    out=dict(proof=p,status='optimum' if p['feasible']else 'no_finite_candidate',
          transformation='设原变量为 x，收入比例为 w，未知最小产量比例为 t>0。以 z=x/t、h=1/t 改写为 Az≤(b+eρ)h。每组总 z 不大于 Rw，收入精确组还须不小于 w。R≥1。仅对有正产量上限及至少一个正的精确收入组，h>0 由两项约束保证。')
    if p['feasible']:
        out.update(minimum_estimate=p['value'])
    out['verification']=check(region,room,shares,revenue,out)
    return out

