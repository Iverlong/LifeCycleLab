"""Data-only supplementation. No executable rules, assignment of production or scoring fields."""
from datetime import date
from core.contract import name,finite,require,ordered,convert,tag
from core.model import evaluate
from .workspace import provenance,dt,BLOCKED

ALLOWED={'container','net_volume','net_mass','chilled','no_added_sugar','juice_share','unconcentrated'}
PACKAGES={'can','glass','pet','hdpe','bag','laminate','freshbox','cup','tin'}
STATUS={'dated','index','history','tentative'}
OBS_KEYS={'where','source','status','observed','locator','features','site_note','note'}


def attach(case,lib,extra):
    if extra is None:return dict(observations=[],patches=[],facts=[])
    require(set(extra)<=set(('enterprise_id','reference_year','sources','observations','patches','facts')),'unsupported annex keys')
    ix=case['intake'];year=ix['year']
    require(extra['enterprise_id']==ix['entity'] and str(extra['reference_year'])==year,'annex belongs to another period or subject')
    sources=set()
    for k,data in extra['sources'].items():
        require(set(data)<=set(('url','title','locator','basis','published_date','rights','limitations','holdout_status','excluded_reason')),'unknown source fields')
        require(not provenance(data,dt(ix['cutoff']))and data['rights'].get('display') is True,'inadmissible annex source')
        require(not BLOCKED.search(' '.join(str(data.get(x,''))for x in ['basis','title','locator','url'])),'protected annex source')
        require(data['url'].startswith('https://'),'source needs original link')
        code='annex/'+name(k)
        lib.source(code,url=data['url'],locator=name(data['locator']),basis=name(data['basis']),
               limitations=name(data['limitations']),permission='local',published=data.get('published_date','unknown'))
        sources.add(code)
    rows=case['catalog'];records=[]
    for q in extra.get('observations',[]):
        require(set(q)<=OBS_KEYS and q['status']in STATUS,'non-observational input')
        require(q['where']and set(q['where'])<={'code','family','variant','brand','name'},'invalid join')
        require(set(q['features'])<=ALLOWED and q['features'],'unrecognized attribute')
        source='annex/'+q['source'];require(source in sources,'unresolved annex source')
        seen_at=dt(q.get('observed'))
        require(not seen_at or not ix['cutoff'] or seen_at<=dt(ix['cutoff']),'observation after cutoff')
        require(all(isinstance(v,str) and v.strip() for v in q['where'].values()),'empty observation join')
        if q['status']=='dated':
            require(seen_at and str(seen_at.year)==year and 'code'in q['where'],'insufficient date join')
        observed=q['features']
        for k,v in observed.items():
            if k=='container':require(v in PACKAGES,'invalid format')
            elif k=='juice_share':require(0<finite(v)<=1,'juice share')
            elif k in ('net_volume','net_mass'):require(0<finite(v)<=100.,'suspicious dimensions')
            else:require(type(v)is bool,'invalid label property')
        require(not ('net_mass'in observed and 'net_volume'in observed),'multiple package dimensions')
        linked=[]
        for pid,row in rows.items():
            if not all(row.get(k,row['fields'].get(k))==v for k,v in q['where'].items()):continue
            entry=dict(features=observed,status=q['status'],source=source,
                       locator=name(q['locator']),site_note=q.get('site_note'),observed=q.get('observed'))
            row.setdefault('supplements',[]).append(entry)
            row['sources']=tuple(sorted(set(row['sources'])|{source}))
            row['supplement_dated']=row.get('supplement_dated',False)or q['status']=='dated'
            linked.append(pid)
        require(linked,'orphan annotation')
        records.append(dict(q,products=linked))
    for k in ('patches','facts'):
        for fact in extra.get(k,[]):
            require('annex/'+fact['source']in sources and name(fact['locator']),'unbound annex')
            if k=='facts':
                specific={'intensity':{'rate','step','multiplier','halfwidth'},'meter':{'basis'},'revenue':{'relation'}}
                require(fact['type']in specific and set(fact)==specific[fact['type']]|{'key','type','unit','source','locator','amount'},
                        'unexpected fields or type in enterprise facts')
                name(fact['key']);name(fact['unit'])
    return dict(observations=records,patches=extra.get('patches',[]),facts=extra.get('facts',[]))


def revise(lib,items,bundles,proposals):
    """Evidence-based edits to shared numerical inputs. Rebuild every dependent result."""
    changes=[];events=[];seen=set()
    for p in proposals:
        require(set(p)=={'kind','key','unit','values','source','locator','reason'},'unexpected patch fields')
        kind=p['kind'];key=name(p['key']);require(kind in ('factor','parameter'),'unsupported object')
        require((kind,key)not in seen,'duplicate patch')
        seen.add((kind,key))
        src='annex/'+name(p['source'])
        book=lib.factors if kind=='factor'else lib.parameters
        require(key in book and src in lib.sources,'unknown parameter or reference')
        before=book[key]
        require(not before.get('gases'),'explicit gas recipes require a new calculation model')
        require(kind!='parameter' or before['role']not in ('observed','constant'),'revise the identity record or redefine the physical constant explicitly')
        # A factor is expressed per unit. The activity unit is its denominator.
        scale=convert(1.,p['unit'],before['unit'])
        values=[x/scale if kind=='factor'else x*scale for x in ordered(p['values'])]
        require(values!=before['values']and (kind!='factor'or(values[0]>=0 and values[1]>0)),'invalid patch')
        book[key]=dict(before,values=values,meaning=name(p['reason']),role='engineering',
                       sources=[src],grade=before['grade'],supersedes=before['sources'])
        events.append(dict(id=key,kind=kind,old=before,new=book[key],locator=p['locator']))
    if proposals:
        for k,rows in bundles.items():
            for i,c in enumerate(rows):
                revised=evaluate(lib,items[k],c['point'],c['program'])
                revised['reference']=c['reference']
                revised['technology']=c['technology']
                if revised!=c:
                    changes.append(dict(case=c['case'],previous=c['vector'],current=revised['vector'],
                        old_meters=c['meters'],new_meters=revised['meters'],delta=revised['impact']-c['impact']))
                rows[i]=revised
    return dict(interventions=events,changed=changes,controls=sum(map(len,bundles.values()))-len(changes))

