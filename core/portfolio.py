"""Generic joint meter incidence, structural alternatives and per-item investigation tasks."""
from collections import defaultdict
from math import fsum
import numpy as np
from .contract import name,finite,require,convert,tag
from .polytope import Region,ablate,check_deletions,distance


def compile_columns(items,bundles,library,scale,unit,driver):
    """x_j denotes equivalent production of configuration j divided by a numerical scale."""
    require(finite(scale)>0,'invalid normalization')
    out={}
    for pid in sorted(bundles):
        item=items[pid]
        for c in bundles[pid]:
            rule=library.programs[c['program']]
            meters={k:(q,rule['meters'][k]['unit'])for k,q in c['meters'].items()}
            q,u=meters[driver]
            amount=convert(q,u,unit)
            require(amount>0,'nonpositive driver')
            labels={'product':pid,'group':item.group,**{'tag.'+k:v for k,v in {**item.labels,**c.get('technology',{})}.items()},
                    **{'switch.'+k:v for k,v in c['point'].items()}}
            key=c['case']
            require(key not in out,'duplicate configuration')
            out[key]=dict(product=pid,labels=labels,
                    flows={k:[v/amount,a]for k,(v,a)in meters.items()},
                    suppliers=sorted(c['coefficients']))
    return out


def selected(meta,query):
    return all(meta.get(k) in (v if isinstance(v,(tuple,list))else [v])for k,v in query.items())


def makegroups(cols,patterns,*,providers=False):
    groups={};what={}
    for pid,entry in cols.items():
        labels=entry['labels']
        def include(names,values):
            code=tag('g',names,values)
            groups.setdefault(code,[]).append(pid)
            what.setdefault(code,dict(zip(names,values)))
        for keys in patterns:
            require(len(set(keys))==len(keys)>0,'invalid grouping dimensions')
            if all(k in labels for k in keys):include(list(keys),[labels[k]for k in keys])
        if providers:
            for k in entry['suppliers']:include(['provider'],[k])
    return groups,what


def problem(columns,shape,bands,*,auxiliaries=()):
    """A band permits a linear sum of metered quantities of the same dimension.
    Coefficients on auxiliary variables must be expressed in the band's unit.
    """
    require(columns,'empty column roster')
    ids=list(columns)
    vars=['aux/'+name(a) for a in auxiliaries]
    r=Region(ids+vars)
    scale=finite(shape['scale'])
    require(scale>0,'positive normalization required')
    one=np.r_[np.ones(len(ids)),np.zeros(len(vars))]
    if shape.get('low') is not None or shape.get('high') is not None:
        r.interval('production',one*scale,shape.get('low'),shape.get('high'),normal=scale)
    basis={}
    for band in bands:
        key=name(band['key']);unit=name(band['unit'])
        require(key not in basis and not key.startswith('~'),'duplicate or reserved constraint')
        vector=np.zeros(r.n)
        for part in band['parts']:
            which=part.get('where',{});meter=part['meter']
            factor=finite(part.get('coefficient',1.))
            hits=0
            for i,(k,c) in enumerate(columns.items()):
                if not selected(c['labels'],which):continue
                hits+=1
                require(meter in c['flows'],'undeclared meter '+meter+' in '+k)
                v,u=c['flows'][meter];vector[i]+=factor*convert(v,u,unit)*scale
            require(hits or part.get('allow_empty')==True,'unbound measurement filter '+key)
        for k,weight in band.get('aux',{}).items():vector+=finite(weight)*r.unit('aux/'+k)
        normal=finite(band['normal'])
        r.interval(key,vector,band.get('low'),band.get('high'),normal=normal,
                   elastic=finite(band.get('elastic',0.)))
        basis[key]=vector
    return r,basis,one


def band_omission(region,bands):
    results={}
    for row in bands:
        k=row['key'];removed=region.extend(drop=(k+'+',k+'-'))
        if not removed.keys:
            results[k]=dict(status='unbounded_without_last_constraint');continue
        v=distance(removed);require(v['feasible'],'structural conflict after omission')
        results[k]=v
    return results


def corridor(region,room):
    require(finite(room)>=0,'negative radius')
    relaxed=Region(region.labels)
    for k,row,b,rate in zip(region.keys,region.rows,region.rhs,region.relax):
        relaxed.row(k,row,b+rate*room,elastic=rate)
    return relaxed


def single_cases(region,columns,original):
    """A common zero-support witness also certifies deletions without another solve."""
    require(original['feasible'],'incompatible premise')
    untouched=[];tests={}
    for key in columns:
        if not original['solution'].get(key,0.):
            untouched.append(key);continue
        ban=region.extend()
        target=ban.unit(key)
        ban.row('~off',target,0.)
        test=ban.solve()
        if not test['feasible']:test['minimum']=region.solve(target)
        tests[key]=test
    return dict(common_witness=untouched,solved=tests,checked=len(untouched)+len(tests))


def exposure(region,columns,shape,items,*,flags=('product',)):
    """For each item, return two jointly feasible endpoints for its share of reference output."""
    out={};scale=shape['scale']
    for pid in sorted({c['product']for c in columns.values()}):
        select=np.array([1. if k in columns and columns[k]['product']==pid else 0. for k in region.labels])
        lo=region.solve(select);hi=region.solve(-select)
        require(lo['feasible'] and hi['feasible'],'missing endpoints')
        out[pid]=dict(minimum=scale*lo['value'],maximum=-scale*hi['value'],lo=lo,hi=hi)
    return out


def block(items,bundles,library,shape,bands,patterns,*,auxiliaries=(),providers=False,buffer=1.e-5):
    cols=compile_columns(items,bundles,library,shape['scale'],shape['unit'],shape['driver'])
    groups,descriptions=makegroups(cols,([['product']]+[v for v in patterns if list(v)!=['product']]),providers=providers)
    require(groups,'no group matched')
    region,basis,one=problem(cols,shape,bands,auxiliaries=auxiliaries)
    exact=ablate(region,groups)
    check=check_deletions(region,groups,exact)
    feasible=exact['original']['feasible']
    radius=0. if feasible else exact['repair']['value']+finite(buffer)
    r=region if feasible else corridor(region,radius)
    inside=exact if feasible else ablate(r,groups)
    relaxed_check=check if feasible else check_deletions(r,groups,inside)
    require(inside['original']['feasible'],'corridor calculation')
    witnesses=single_cases(r,cols,inside['original'])
    effects=exposure(r,cols,shape,items)
    affected=defaultdict(list)
    for k in inside['ranking']:
        v=inside['scores'][k]
        if not v['needed']:continue
        members=sorted({cols[z]['product'] for z in groups[k]})
        for pid in members:affected[pid].append(k)
    counter,base=exact['repair']['solution'],exact['repair']['value']
    arg=np.array([counter.get(k,0.)for k in region.labels])
    chart={}
    for band in bands:
        k=band['key'];x=float(basis[k]@arg)
        violation=max(0.,x-band['high'] if band.get('high')is not None else 0.,
                      band['low']-x if band.get('low')is not None else 0.)
        chart[k]=dict(at_minimax=x,absolute_gap=violation,
             relative_gap=violation/band['elastic'] if band.get('elastic') else None)
    return dict(shape=shape,bands=bands,aux=list(auxiliaries),matrix=region.export(),groups=groups,
        descriptions=descriptions,compatible=feasible,exact=exact,exact_check=check,
        radius=radius,additional_tolerance=(0. if feasible else buffer),
        corridor=None if feasible else inside,corridor_check=relaxed_check,
        singleton=witnesses,exposure=effects,affected=dict(affected),
        forensics=chart,without_measurement=band_omission(region,bands),
        conclusion=('exact' if feasible else 'conditional_on_minimax_corridor'),
        limits='Weights are witnesses in a continuous mixture, not production estimates. '
        'A necessity refers to the entire group under this scope. A product in a group may still be dispensable. '
        'If exact constraints conflict, all conditional quantities are explicitly restricted to the stated wider region.')


def replay_block(data):
    """No optimizer call. Reconstruct every certificate against the recorded matrix."""
    r=Region.load(data['matrix'])
    a=check_deletions(r,data['groups'],data['exact'])
    active=data['exact']
    if not data['compatible']:
        r=corridor(r,data['radius']);active=data['corridor']
        second=check_deletions(r,data['groups'],active)
    else:second=a
    e=[];n=data['singleton'];x=active['original']['solution']
    ids={k for k in r.labels if not k.startswith('aux/')}
    singles=n['solved'];others=n['common_witness']
    require(set(singles)|set(others)==ids and len(others)+len(singles)==len(ids)==n['checked'],'lost interventions')
    require(all(x.get(k,0.)==0. for k in others),'bad common witness')
    for k,p in singles.items():
        test=r.extend();test.row('~off',r.unit(k),0.)
        e.append(test.verify(p,np.zeros(test.n)))
        if not p['feasible']:e.append(r.verify(p['minimum'],r.unit(k)))
    for k,w in data['without_measurement'].items():
        if w.get('status'):continue
        removed=Region.load(data['matrix']).extend(drop=(k+'+',k+'-')).elastic()
        e.append(removed.verify(w,removed.unit('~slack')))
    for pid,z in data['exposure'].items():
        group=tag('g',['product'],[pid]);members=set(data['groups'][group])
        q=np.array([float(k in members)for k in r.labels])
        e.extend([r.verify(z['lo'],q),r.verify(z['hi'],-q)])
        require(z['minimum']==z['lo']['value']*data['shape']['scale'] and
                z['maximum']==-z['hi']['value']*data['shape']['scale'],'incorrect item bounds')
    return dict(group_checks=[a,second],additional_proofs=len(e),worst=max(a['worst'],second['worst'],*e))

