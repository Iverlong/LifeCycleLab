"""Identifiability of a common denominator from several rounded statistics.
All data are positive. Rounding intervals are open at the lower denominator edge.
"""
from fractions import Fraction as Q
from decimal import Decimal,localcontext,ROUND_HALF_UP
from .contract import name,require


def fit(rows,offset=Q(0),omit=None):
    bands={}
    for k,(total,step,scale,tick,spread) in rows.items():
        if k==omit:continue
        a=total-spread;b=total+spread
        require(0<a<=b and tick>1 and scale>0 and step>0,'unsupported small or nonpositive rate')
        bands[k]=(a*scale/step/(tick+Q(1,2)-offset),b*scale/step/(tick-Q(1,2)-offset))
    if not bands:return None
    low=max(bands,key=lambda k:bands[k][0]);high=min(bands,key=lambda k:bands[k][1])
    x=bands[low][0];y=bands[high][1]
    return dict(minimum=float(x),maximum=float(y),gap=float(x-y),lower_label=low,upper_label=high,
          compatible=x<y,example=float((x+y)/2) if x<y else None,
          exact=[str(x),str(y)],ranges={k:list(map(float,v))for k,v in bands.items()})


def reconcile(metrics):
    """Fixed displayed totals, then allow a declared absolute rounding error on totals.
    Test direct and two-stage rounding, one-sided display conventions and leave-one-out.
    """
    if not metrics:return None
    methods={'nearest':Q(0),'one_extra_place':Q(1,20),'two_extra_places':Q(1,200),
             'truncated':Q(-1,2),'ceiling':Q(1,2)}
    out={}
    for mode in ('fixed','rounded'):
        eq={}
        for row in metrics:
            k=name(row['id']);require(k not in eq,'duplicate intensity observation')
            amount,step,scale,rate,spread=[Q(str(row.get(t,0)))for t in ('amount','step','multiplier','rate','halfwidth')]
            require(step>0 and spread>=0,'invalid precision')
            tick=rate/step
            require(tick.denominator==1,'off-scale report')
            eq[k]=(amount,step,scale,tick,spread if mode=='rounded' else Q(0))
        group={label:fit(eq,d)for label,d in methods.items()}
        group['omitting']={k:fit(eq,omit=k)for k in eq}
        out[mode]=group
    # Independent decimal forward check at a strictly interior integer witness when one exists.
    for key,digits in [('nearest',0),('one_extra_place',1),('two_extra_places',2)]:
        row=out['fixed'][key]
        if not row['compatible']:continue
        n=round(row['example'])
        if not row['minimum']<n<row['maximum']:continue
        checks={}
        with localcontext()as ctx:
            ctx.prec=42
            for t in metrics:
                D=lambda k:Decimal(str(t[k]))
                q=D('amount')*D('multiplier')/Decimal(n)/D('step')
                first=q.quantize(Decimal(10)**-digits,rounding=ROUND_HALF_UP)
                res=first.quantize(Decimal(1),rounding=ROUND_HALF_UP)*D('step')
                require(res==D('rate'),'forward display check')
                checks[t['id']]=str(res)
        row['verified']=dict(hypothesis=n,display=checks)
    return out

