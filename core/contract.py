"""Pure contracts and a reproducible experiment frame."""
from __future__ import annotations
from dataclasses import dataclass, field
from hashlib import sha256
from itertools import product
import json,math,re
from typing import Any,Iterable,Mapping


class ContractError(ValueError):
    """Rejected input or use outside a declared scope."""


def require(condition,why):
    if not condition:raise ContractError(why)


def finite(x,name='numeric value'):
    require(isinstance(x,(int,float)) and not isinstance(x,bool) and math.isfinite(x),str(name)+' must be finite')
    return float(x)


def canonical(x):
    return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')


def digest(x):
    return sha256(canonical(x)).hexdigest()


def tag(kind,*args):
    return kind+'-'+digest(args)[:20]


def name(value):
    require(isinstance(value,str) and bool(value.strip()) and value==value.strip() and not any(ord(c)<32 for c in value),
            'nonempty text required')
    return value


def ordered(values,*,positive=False):
    require(len(values)==3,'expected low, central and high')
    a,b,c=map(finite,values)
    require(a<=b<=c and (not positive or a>0),'invalid bounds')
    return (a,b,c)

# To/from base units within each dimension. No interconversion by implicit density or count.
UNITS={'mass':{'mg':1e-6,'g':.001,'kg':1.,'t':1000.},
       'volume':{'mL':.001,'L':1.,'m3':1000.},
       'energy':{'kJ':.001,'MJ':1.,'GJ':1000.,'kWh':3.6,'MWh':3600.},
       'work':{'kgkm':.001,'tkm':1.},'distance':{'m':.001,'km':1.},
       'area':{'m2':1.},'count':{'piece':1.,'dozen':12.},'time':{'h':1.,'min':1./60.}}
INDEX={k:(dimension,v)for dimension,group in UNITS.items()for k,v in group.items()}


def convert(x,unit,target):
    x=finite(x);name(unit);name(target)
    if unit==target:return x
    require(unit in INDEX and target in INDEX and INDEX[unit][0]==INDEX[target][0],
            f'no conversion {unit} to {target}')
    return x*INDEX[unit][1]/INDEX[target][1]


@dataclass(frozen=True)
class Item:
    key:str
    title:str
    unit:str
    equivalent:float
    equivalent_unit:str
    group:str
    comparable:str
    labels:dict
    sources:tuple
    def __post_init__(self):
        for v in (self.key,self.title,self.unit,self.equivalent_unit,self.group,self.comparable):name(v)
        require(finite(self.equivalent)>0,'nonpositive reference flow')
        require(self.sources and len(set(self.sources))==len(self.sources),'missing or repeated identity evidence')
        for s in self.sources:name(s)
        for k,v in self.labels.items():name(k);name(v)


@dataclass(frozen=True)
class Axis:
    key:str
    levels:tuple
    reference:str
    reason:str
    def __post_init__(self):
        name(self.key);name(self.reason)
        require(self.reference in self.levels and len(set(self.levels))==len(self.levels),'invalid axis '+self.key)
        for a in self.levels:name(a)


def experiments(axes: Iterable[Axis]):
    seq=sorted(axes,key=lambda ax:ax.key)
    require(len(seq)==len({ax.key for ax in seq}),'duplicate axis')
    baseline={a.key:a.reference for a in seq}
    for point in product(*(a.levels for a in seq)):
        values={a.key:v for a,v in zip(seq,point)}
        yield (values,values==baseline)


def run_grid(item:Item,axes,builder,*,exclude=None):
    """An exclusion is data, not a swallowed exception. Failing to build cannot silently remove a cell."""
    cases=[];out=[];axes=tuple(axes);seen=set()
    for levels,reference in experiments(axes):
        case=tag('m',item.key,levels)
        require(case not in seen,'case alias collision');seen.add(case)
        why=exclude(item,levels) if exclude else None
        if why is not None:
            require(not reference,'reference cannot be excluded')
            out.append(dict(id=case,point=levels,reason=name(why)))
            continue
        result=builder(item,levels)
        require(result['product']==item.key and result['unit']==item.unit and result['point']==levels,
                'wrong reference flow or scenario')
        require(result['case']==case,'scenario identity')
        result['reference']=reference
        cases.append(result)
    expected=math.prod(len(a.levels)for a in axes)
    require(len(cases)+len(out)==expected and sum(c['reference']for c in cases)==1,'incomplete grid')
    return cases,dict(product=item.key,planned=expected,completed=len(cases),excluded=out,
                      axes=[dict(key=a.key,levels=list(a.levels),reference=a.reference,reason=a.reason) for a in axes],
                      cases=[c['case']for c in cases])

