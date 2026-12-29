"""Compile numerical activity recipes into a replayable operation graph.
Branches are scenario choices, never comparisons of live numbers. Raw data do not execute code.
"""
from __future__ import annotations
from math import fsum,isclose
from dataclasses import dataclass
import operator
from .contract import digest,tag,require,finite,name,convert,ordered

OPS={'+':operator.add,'-':operator.sub,'*':operator.mul,'/':operator.truediv,'^':operator.pow,
     'min':min,'max':max}


def add(book,key,data):
    prior=book.setdefault(key,data)
    require(prior==data,'conflicting definition '+key)
    return key


def verified_source(source):
    for field in ('locator','basis','limitations'):name(source[field])
    require(source.get('permission')=='local','unknown compute rights')
    return source


class Library:
    """One immutable definition per source, parameter, and supplier in a run."""
    def __init__(self,indicator):
        self.indicator=name(indicator)
        self.sources={};self.factors={};self.parameters={};self.programs={}
    def source(self,key,**data):
        return add(self.sources,name(key),verified_source(data))
    def specification(self,key,unit,values,label,sources,grade,meaning,*,role='assumption',prompt=None):
        require(sources and all(x in self.sources for x in sources),'unknown source '+key)
        require(role in ('assumption','engineering','observed','proxy','constant'),'invalid role')
        return dict(unit=name(unit),values=list(ordered(values)),label=name(label),
                    sources=sorted(set(sources)),grade=name(grade),meaning=name(meaning),role=role,
                    prompt=name(prompt)if prompt else None)
    def parameter(self,key,*args,**kw):
        return add(self.parameters,name(key),self.specification(key,*args,**kw))
    def factor(self,key,*args,gases=None,**kw):
        v=self.specification(key,*args,**kw)
        require(v['values'][0]>=0 and v['values'][1]>0,'positive intensity required')
        if gases:
            require(len({name(t['id'])for t in gases})==len(gases),'duplicate elementary flow')
            require(all(name(t['version'])and name(t['name'])and finite(t['kg'])>0 and finite(t['cf'])>0 for t in gases),'invalid release factors')
            require(isclose(fsum(t['kg']*t['cf']for t in gases),v['values'][1],rel_tol=1e-10),
                    'release and central score differ '+key)
            v['gases']=gases
        v['indicator']=self.indicator
        return add(self.factors,name(key),v)
    def export(self):
        return {k:getattr(self,k)for k in ('indicator','sources','parameters','factors','programs')}


class Term:
    __slots__=('owner','id')
    def __init__(self,owner,i):self.owner=owner;self.id=i
    def op(self,op,a,b):return self.owner.operation(op,a,b)
    def __add__(self,x):return self.op('+',self,x)
    def __radd__(self,x):return self.op('+',x,self)
    def __sub__(self,x):return self.op('-',self,x)
    def __rsub__(self,x):return self.op('-',x,self)
    def __neg__(self):return self.op('-',0.,self)
    def __mul__(self,x):return self.op('*',self,x)
    def __rmul__(self,x):return self.op('*',x,self)
    def __truediv__(self,x):return self.op('/',self,x)
    def __rtruediv__(self,x):return self.op('/',x,self)
    def __pow__(self,x):return self.op('^',self,x)
    def min(self,x):return self.op('min',self,x)
    def max(self,x):return self.op('max',self,x)
    def __bool__(self):raise TypeError('use scenario switches or min/max')
    def __eq__(self,x):raise TypeError('numeric control flow would invalidate replay')


class Recipe:
    def __init__(self,library,item,point):
        self.lib=library;self.item=item;self.point=dict(point)
        self.nodes=[];self.cache={};self.flows={};self.meters={};self.balances={};self.limits={}
    def node(self,*op):
        if op not in self.cache:
            self.cache[op]=len(self.nodes);self.nodes.append(list(op))
        return Term(self,self.cache[op])
    def ensure(self,v):
        if isinstance(v,Term):
            require(v.owner is self,'mixed recipe');return v.id
        return self.node('num',finite(v)).id
    def operation(self,op,a,b):
        require(op in OPS,'unsupported operation')
        return self.node(op,self.ensure(a),self.ensure(b))
    def p(self,key,unit,slot=1):
        require(slot in (0,1,2)and key in self.lib.parameters,'invalid parameter '+key)
        entry=self.lib.parameters[key];convert(1.,entry['unit'],unit)
        v=self.node('read',key,int(slot))
        return v if unit==entry['unit'] else v*convert(1.,entry['unit'],unit)
    def flow(self,key,quantity,unit,factor,stage,service,*,label=None):
        ef=self.lib.factors[factor]
        require(key not in self.flows,'duplicate exchange '+key)
        scale=convert(1.,unit,ef['unit'])
        self.flows[name(key)]=dict(quantity=self.ensure(quantity if scale==1. else quantity*scale),
            source=name(factor),group=name(stage),service=name(service),label=name(label or ef['label']))
    def meter(self,key,v,unit,*,signed=False):
        require(key not in self.meters,'duplicate meter '+key)
        self.meters[name(key)]=dict(node=self.ensure(v),unit=name(unit),signed=bool(signed))
    def balance(self,key,input,output,unit):
        require(key not in self.balances,'duplicate balance')
        self.balances[name(key)]=dict(inlet=self.ensure(input),outlet=self.ensure(output),unit=name(unit))
    def guard(self,key,v,low=None,high=None):
        require(key not in self.limits and (low is not None or high is not None),'empty limit')
        self.limits[name(key)]=dict(node=self.ensure(v),low=None if low is None else finite(low),
                                    high=None if high is None else finite(high))
    def finish(self):
        require(self.flows and self.balances,'no activities or balances')
        require(all(k in self.lib.sources for k in self.item.sources),'unknown identity source')
        rule=dict(nodes=self.nodes,flows=self.flows,meters=self.meters,balances=self.balances,limits=self.limits)
        key=tag('p',rule)
        add(self.lib.programs,key,rule)
        return evaluate(self.lib,self.item,self.point,key)


def replay(rule,parameters,overrides=None):
    """Accept numeric replacements by parameter key or (key,slot). Never eval strings."""
    over=overrides or {};vals=[]
    for row in rule['nodes']:
        op=row[0]
        if op=='num':v=row[1]
        elif op=='read':
            k,i=row[1:]
            v=over.get((k,i),over.get(k,parameters[k]['values'][i]))
        else:
            i,j=row[1:]
            require(op in OPS and 0<=i<len(vals)and 0<=j<len(vals),'not a forward program')
            v=OPS[op](vals[i],vals[j])
        vals.append(finite(v,op))
    for k,q in rule['limits'].items():
        x=vals[q['node']]
        require((q['low'] is None or x>=q['low']-1.e-11) and (q['high'] is None or x<=q['high']+1.e-11),'out of domain '+k)
    balances={}
    for k,v in rule['balances'].items():
        a=vals[v['inlet']];b=vals[v['outlet']]
        require(min(a,b)>=-1.e-11 and isclose(a,b,rel_tol=1.e-10,abs_tol=1.e-11),'unclosed '+k)
        balances[k]=[a,b]
    meters={k:vals[v['node']]for k,v in rule['meters'].items()}
    require(all(x>=-1.e-11 or rule['meters'][k]['signed']for k,x in meters.items()),'negative meter')
    flows={k:vals[v['quantity']]for k,v in rule['flows'].items()}
    require(min(flows.values())>=-1.e-11,'negative consumption')
    return {k:q for k,q in flows.items() if q>1.e-15},meters,balances


def dependencies(rule):
    parents=[]
    for op in rule['nodes']:
        if op[0]=='num':d=set()
        elif op[0]=='read':d={(op[1],op[2])}
        else:d=parents[op[1]]|parents[op[2]]
        parents.append(d)
    result={}
    for section,ix in [('flows','quantity'),('meters','node'),('balances','inlet'),('balances','outlet'),('limits','node')]:
        for k,row in rule[section].items():
            for par in parents[row[ix]]:result.setdefault(par,set()).add(section+'/'+k)
    return result


def evaluate(lib,item,point,key,*,overrides=None):
    rule=lib.programs[key]
    flows,meters,balances=replay(rule,lib.parameters,overrides)
    terms=[];services={};stages={};loads={}
    for k,v in sorted(flows.items()):
        d=rule['flows'][k];f=d['source'];ef=lib.factors[f]
        mass=v*ef['values'][1]
        row=dict(key=k,source=f,quantity=v,unit=ef['unit'],factor=ef['values'][1],
                 impact=mass,group=d['group'],service=d['service'],label=d['label'])
        if ef.get('gases'):row['gases']=ef['gases']
        terms.append(row)
        services.setdefault(d['service'],[]).append(mass);stages.setdefault(d['group'],[]).append(mass)
        loads.setdefault(f,[]).append(v)
    require(terms,'all-zero inventory')
    sums=lambda m:{k:fsum(v)for k,v in sorted(m.items())}
    score=fsum(t['impact']for t in terms)
    vector=digest([[t[k]for k in ('source','unit','quantity','factor','group','service','key')]for t in terms]+[item.unit])
    # The numerical inventory fingerprint ignores arbitrary display labels, codes and service splits.
    coeff=sums(loads)
    inventory=digest([item.unit,[(k,v,lib.factors[k]['unit'])for k,v in coeff.items()]])
    return dict(case=tag('m',item.key,point),product=item.key,unit=item.unit,point=dict(point),
                program=key,vector=vector,inventory=inventory,terms=terms,services=sums(services),
                stages=sums(stages),impact=score,coefficients=coeff,indicator=lib.indicator,
                equivalent=item.equivalent,equivalent_unit=item.equivalent_unit,
                intensity=score/item.equivalent,meters=meters,balances=balances)

