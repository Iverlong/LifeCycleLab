"""Trace, intervene and replay; never infer support from coincident rounded scores."""
from collections import defaultdict
from math import fsum,isclose
from .model import dependencies,replay
from .contract import digest,require,finite,ContractError


def changed(a,b):
    return sorted(k for k in a.keys()|b.keys() if not isclose(a.get(k,0.),b.get(k,0.),abs_tol=1.e-13,rel_tol=1.e-12))


def graph(lib,cases):
    """Edge list is shared by cases with the same compiled activity program."""
    edge={};used=defaultdict(list);sources=defaultdict(list)
    for c in cases:used[c['program']].append(c['case'])
    for k in sorted(used):
        program=lib.programs[k]
        d=dependencies(program)
        edge[k]=dict(parameters=[[p,i,sorted(v)]for (p,i),v in sorted(d.items())],
                     factors={t:a['source'] for t,a in sorted(program['flows'].items())},
                     cases=sorted(used[k]))
    for group,table in [('parameter',lib.parameters),('factor',lib.factors)]:
        for k,z in sorted(table.items()):
            for src in z['sources']:sources[src].append([group,k])
    return dict(programs=edge,from_source=dict(sources))


def interventions(lib,cases):
    """Clamp one shared parameter at a time for *all* of its consumers.
    A rejected state invalidates that shared clamp, not just one convenient product.
    """
    trace=graph(lib,cases)
    consumers=defaultdict(list)
    for q in cases:
        consumers[q['program']].append(q)
    records={};indices=defaultdict(dict)
    def update(role,k,scenario,c,impact,exchanges,meters,valid=True):
        rec=records.setdefault(role+'/'+k,dict(role=role,key=k,tests={},members=set()))
        pid=c['product'];rec['members'].add(pid)
        t=rec['tests'].setdefault(scenario,dict(calls=0,changed=0,invalid=[],responses=set(),physical=set(),
            effect_abs=0.,witness=None,valid=True))
        t['calls']+=1
        if not valid:
            t['invalid'].append(c['case']);t['valid']=False
            return
        t['responses'].update(exchanges);t['physical'].update(meters)
        d=(impact-c['impact'])/c['equivalent']
        if exchanges or meters or abs(d)>1.e-13:t['changed']+=1
        if t['witness']is None or abs(d)>t['effect_abs']:
            t.update(witness=dict(case=c['case'],from_impact=c['impact'],to_impact=impact,delta_intensity=d),effect_abs=abs(d))
        key=role+'/'+k
        v=indices[pid].get(key)
        response=abs(d)/c['intensity']
        if not v or response>v['relative']:
            indices[pid][key]=dict(case=c['case'],change=d,level=scenario,relative=response)
    for program,rows in consumers.items():
        q=lib.programs[program]
        parents=dependencies(q);end=defaultdict(set)
        for (k,slot),targets in parents.items():end[k].update(targets)
        # The program fully specifies the numerical inputs. All uses of a program must agree.
        old,meters,balances=replay(q,lib.parameters)
        for c in rows:
            require(old=={a['key']:a['quantity']for a in c['terms']} and meters==c['meters'] and balances==c['balances'],
                    'stale replay '+c['case'])
        for k in sorted(end):
            atom=lib.parameters[k];v=atom['values']
            if v[0]==v[2]:continue
            for side,s in [('low',0),('high',2)]:
                try:
                    fresh,g,_=replay(q,lib.parameters,{k:v[s]})
                except (ContractError,ZeroDivisionError):
                    for c in rows:update('parameter',k,side,c,None,(),(),False)
                    continue
                diff=changed(old,fresh);agg=changed(meters,g)
                require(all('flows/'+h in end[k]for h in diff) and all('meters/'+h in end[k]for h in agg),
                        'missing incidence for '+k)
                after=fsum(x*lib.factors[q['flows'][t]['source']]['values'][1] for t,x in fresh.items())
                for c in rows:update('parameter',k,side,c,after,diff,agg)
        for c in rows:
            for k,load in c['coefficients'].items():
                f=lib.factors[k];v=f['values']
                if v[0]==v[2]:continue
                keys=[t['key']for t in c['terms']if t['source']==k]
                for side,s in [('low',0),('high',2)]:
                    d=load*(v[s]-v[1])
                    check=fsum(t['quantity']*(v[s] if t['source']==k else t['factor'])for t in c['terms'])
                    require(isclose(c['impact']+d,check,rel_tol=1.e-11,abs_tol=1.e-12),'shared factor intervention')
                    update('factor',k,side,c,check,keys if d else [],[])
    for v in records.values():
        v['members']=sorted(v['members'])
        for z in v['tests'].values():
            z['responses']=sorted(z['responses']);z['physical']=sorted(z['physical'])
        require(v['tests']['low']['calls']==v['tests']['high']['calls'],'asymmetric replay')
    cards={}
    for pid,y in indices.items():
        ok=[k for k in y if records[k]['tests'][y[k]['level']]['valid']]
        cards[pid]=[dict(id=k,**y[k])for k in sorted(ok,key=lambda k:(-y[k]['relative'],k))]
    return dict(graph=trace,experiments=records,ranking=cards,
                calls=sum(t['calls']for v in records.values()for t in v['tests'].values()),
                definition='Single evidence variable forced to its registered endpoint everywhere, replacing every level. Factor interventions change only the declared characterization. Other assumptions and technology choices are held fixed. Inadmissible joint changes are not used for prioritization.')


def edit_run(lib,cases,updates):
    """Return a change plan and numerical patches for an attributed, central or bounded edit.
    Editing a parameter triple does not change the formula. Structural edits need recompilation.
    """
    from .contract import ordered
    overrides={};used=set()
    for k,v in updates.items():
        before=lib.parameters[k];values=ordered(v['values'])
        require(before['unit']==v['unit']and v['source']in lib.sources,'unbound proposal')
        for i,q in enumerate(values):
            if q!=before['values'][i]:overrides[k,i]=q
    require(overrides,'no change')
    edited={};controls=[];affected=[];cache={}
    for c in cases:
        key=c['program'];p=lib.programs[key]
        if key not in cache:cache[key]=set(dependencies(p))&overrides.keys()
        trigger=cache[key]
        if not trigger:
            controls.append(c['case']);continue
        affected.append(c['case']);used.update(trigger)
        flows,meters,balance=replay(p,lib.parameters,overrides)
        changed_flows=changed(flows,{t['key']:t['quantity']for t in c['terms']})
        changed_meters=changed(meters,c['meters'])
        impact=fsum(v*lib.factors[p['flows'][t]['source']]['values'][1] for t,v in flows.items())
        edited[c['case']]=dict(impact=impact,delta=impact-c['impact'],meters=meters,flows=flows,balances=balance,
                 dependency=sorted(trigger),changed_flows=changed_flows,changed_meters=changed_meters)
    return dict(used=sorted(used),unused=sorted(set(overrides)-used),affected=affected,controls=controls,edits=edited,
                refresh=['portfolio','comparisons','challenges','proofs','native','cards','reports'])

