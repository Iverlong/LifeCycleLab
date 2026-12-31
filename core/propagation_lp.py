"""Carry all shared end-point interventions into coupled linear systems.

Factor changes cannot affect physical meters. Work exclusively on declared meter
and reference-flow quantities. No brand, semantic group label or meter name required.
"""
import math,collections
import numpy as np
from .contract import require,finite,convert,digest,ContractError
from .model import replay,dependencies
from .polytope import Region,distance
from .portfolio import corridor


def meter_experiments(lib,rows,register,needed):
    """One numerical execution per relevant end point and distinct program.

    A source used at several registered levels is clamped globally at the
    requested level, including every occurrence in entirely different items.
    """
    used=collections.defaultdict(list)
    for row in rows:used[row['program']].append(row['case'])
    affected=collections.defaultdict(list)
    for code in sorted(used):
        target=collections.defaultdict(set)
        for (k,i),edges in dependencies(lib.programs[code]).items():
            target[k].update(z[7:] for z in edges if z.startswith('meters/'))
        for k,cols in target.items():
            if cols.intersection(needed):affected[k].append(code)
    for handle,record in sorted(register['experiments'].items()):
        for side,i in [('low',0),('high',2)]:
            key=record['key']
            if not record['tests'][side]['valid']:
                yield handle,side,'outside_domain',{}
            elif record['role']!='parameter'or key not in affected:
                yield handle,side,'no_path',{}
            else:
                value=lib.parameters[key]['values'][i];by_key={}
                for p in affected[key]:
                    _,new,_=replay(lib.programs[p],lib.parameters,{key:value})
                    for j in used[p]:by_key[j]=new
                yield handle,side,'evaluated',by_key


def basis(lib,by_id,model):
    raw=model['matrix'];r=Region.load(raw)
    require(not model['aux'],'coupled perturbation requires direct observation rows')
    shape=model['shape'];target=shape['driver']
    factor=[];cells=[]
    for band in model['bands']:
        part,=band['parts']
        require(set(part)=={'meter'},'non-direct observation')
        key=band['key']
        slots=[(r.keys.index(key+sign),orient)for sign,orient in [('-',-1.),('+',1.)]if key+sign in r.keys]
        cells.append((part['meter'],slots,band['unit'],shape['scale']/band['normal']))
    for case in r.labels:
        row=by_id[case];rule=lib.programs[row['program']]
        unit=rule['meters']
        base=convert(1.,unit[target]['unit'],shape['unit'])
        factor.append([(convert(1.,unit[k]['unit'],u)/base*t)for k,z,u,t in cells])
    return r,target,cells,factor


def rebuild(source,updates):
    r,target,cells,factor=source
    a,b=r.array();table=a.copy();selected=0
    for key,m in updates.items():
        index=r.index.get(key)
        if index is None:continue
        selected+=1
        denominator=m[target]
        if denominator<=0.:return None,selected,None
        for (k,slots,u,t),ratio in zip(cells,factor[index]):
            v=m[k]*ratio/denominator
            for slot,sgn in slots:table[slot,index]=sgn*v
    # Only remove arithmetic noise from changing the order of unit conversions.
    mask=~np.isclose(table,a,rtol=1.e-13,atol=1.e-14)
    count=int(np.sum(np.any(mask,axis=0)))
    if not count:return r,selected,0
    active=Region(r.labels)
    for k,line,y,e in zip(r.keys,table,b,r.relax):active.row(k,line,y,elastic=e)
    return active,selected,count


def floor_check(r,by_item,scale,witness=None):
    """All product minima. A zero in a nonnegative feasible witness certifies zero directly."""
    if witness is None:witness=r.solve()
    if not witness['feasible']:return dict(whole=witness,possible=False)
    solution=witness['solution'];answers={}
    for item,members in by_item.items():
        if not any(solution.get(j,0.)>0 for j in members):continue
        mask=np.zeros(r.n);mask[[r.index[j]for j in members]]=1.
        result=r.solve(mask)
        require(result['feasible'],'failed to bound member')
        answers[item]=result
    return dict(whole=witness,possible=True,solved=answers,
        positive={k:t['value']*scale for k,t in answers.items()if t['value']>1.e-9},
        total=len(by_item),zero_by_witness=len(by_item)-len(answers))


def fixed_and_near(r,model,members,buffer):
    p=distance(r)
    require(p['feasible'],'failure to relax physical constraints')
    closest=p['value']
    original=None
    # Do not treat a small positive residual as evidence of feasibility.
    if closest<1.e-7:original=r.solve()
    strict=bool(original and original['feasible'])
    radius=0. if strict else closest+buffer
    near=floor_check(corridor(r,radius),members,model['shape']['scale'],original if strict else None)
    require(near['possible'],'lost optimum in response')
    if model['radius']==radius:prior={'same_as':'near'}
    else:prior=floor_check(corridor(r,model['radius']),members,model['shape']['scale'])
    return dict(repair=p,exact=original,strict=strict,radius=radius,near=near,prior=prior)


def verify_bounds(region,members,scale,entry):
    wu=entry['whole'];zero=np.zeros(region.n)
    errors=[region.verify(wu,zero)]
    require(entry['possible']==wu['feasible'],'response status')
    if entry['possible']:
        solved=entry['solved']
        require(set(solved)<=set(members) and entry['total']==len(members)
                and len(members)==entry['zero_by_witness']+len(solved),'response counts')
        for k,ids in members.items():
            if k in solved:
                q=np.zeros(region.n);q[[region.index[j]for j in ids]]=1.
                errors.append(region.verify(solved[k],q))
            else:require(all(wu['solution'].get(j,0.)<=0 for j in ids),'invalid omitted minimum')
        require(entry['positive']=={k:v['value']*scale for k,v in solved.items()if v['value']>1.e-9},'floor summary')
    return errors


def verify_solve(r,members,model,v,buffer):
    er=r.elastic();z=v['repair']
    errors=[er.verify(z,er.unit('~slack'))]
    if v['exact']:errors.append(r.verify(v['exact'],np.zeros(r.n)))
    strict=bool(v['exact']and v['exact']['feasible'])
    require(v['strict']==strict and v['radius']==(0. if strict else z['value']+buffer),'wrong response domain')
    for label,radius in [('near',v['radius']),('prior',model['radius'])]:
        if 'same_as'in v[label]:
            require(label=='prior'and radius==v['radius']and v[label]['same_as']=='near','bad equivalence')
            continue
        errors.extend(verify_bounds(corridor(r,radius),members,model['shape']['scale'],v[label]))
    return dict(checks=len(errors),worst=max(errors))


def effect_index(summary,model,members,proofs):
    nominal=model['exact']['repair']['value'];scale=model['shape']['scale']
    focus={k:v['minimum'] for k,v in model['exposure'].items() if v['minimum']>1.e-9*scale}
    feed=collections.defaultdict(list);best=[];agree=[]
    for handle,points in summary.items():
        for level,state in points.items():
            if state['status']!='solved':continue
            v=proofs[state['case']];test=v['prior']
            if 'same_as'in test:test=v['near']
            low=v['repair']['value'];change=low-nominal
            best.append(dict(id=handle,level=level,new=low,change=change,exact=v['strict']))
            if v['strict']:agree.append([handle,level])
            for label,q in [('near',v['near']),('prior',test)]:
                if not q['possible']:continue
                for pid in sorted(set(focus)|set(q['positive'])):
                    old=focus.get(pid,0.);new=q['positive'].get(pid,0.)
                    if abs(old-new)<1.e-9*scale:continue
                    feed[pid].append(dict(id=handle,level=level,domain=label,old=old,new=new,
                        removes=old>0 and new==0,creates=old==0 and new>0))
    order=lambda t:(-abs(t['change']),t['id'],t['level'])
    return dict(used=sorted(best,key=order),nominal=nominal,exact=agree,original_positive=focus,
                members={k:sorted(events,key=lambda x:(not (x['removes']or x['creates']),x['domain']!='prior',
                    -abs(x['new']-x['old']),x['id'],x['level']))for k,events in feed.items()})


def propagate(lib,rows,register,org,*,buffer=1.e-5,expected=None):
    """Rebuild the physical matrix after every registered endpoint. Optional proof-only replay."""
    base={};output={};groups={};seen={};required=set()
    by_id={c['case']:c for c in rows}
    for scope,z in org.get('blocks',{}).items():
        if z.get('status')!='projected':continue
        model=z['proof']
        r,target,cells,rates=base[scope]=basis(lib,by_id,model)
        required.update([target,*[k for k,*_ in cells]])
        members=groups[scope]=collections.defaultdict(list)
        for k in r.labels:members[by_id[k]['product']].append(k)
        output[scope]=dict(endpoints={},solves={},members=len(members))
        seen[scope]=set()
        _,_,noise=rebuild(base[scope],{i:by_id[i]['meters']for i in r.labels})
        require(noise==0,'cannot reconstruct original matrix')
    if not base:return dict(scopes={},status='no_projection',reason=org['status'])
    for key,level,flag,change in meter_experiments(lib,rows,register,required):
        for name,target in output.items():
            spec=target['endpoints'].setdefault(key,{})
            if flag!='evaluated':
                spec[level]=dict(status=flag);continue
            active,visited,shift=rebuild(base[name],change)
            if shift is None or not shift:
                spec[level]=dict(status='invalid_driver'if shift is None else 'unchanged',visited=visited);continue
            matrix=active.array()[0]
            # A key identifies the entire physical coefficient array, with row and column order fixed by the original model.
            import hashlib
            hid=hashlib.sha256(np.asarray(matrix,dtype='<f8').tobytes(order='C')).hexdigest()
            spec[level]=dict(status='solved',case=hid,visited=visited,changed=shift)
            if hid in seen[name]:continue
            seen[name].add(hid)
            model=org['blocks'][name]['proof']
            answer=(fixed_and_near(active,model,groups[name],buffer)if expected is None else
                    dict(expected['scopes'][name]['solves'][hid]))
            answer['verified']=verify_solve(active,groups[name],model,answer,buffer)
            target['solves'][hid]=answer
    for name,z in output.items():
        require(len(z['endpoints'])==len(register['experiments'])and all(len(v)==2 for v in z['endpoints'].values()),'skipped response')
        z['effect']=effect_index(z['endpoints'],org['blocks'][name]['proof'],groups[name],z['solves'])
        z['coverage']=dict(collections.Counter(x['status']for v in z['endpoints'].values()for x in v.values()))
    result=dict(scopes=output,buffer=buffer,status='replayed',definition=
          '每次只改变一个参数，所有使用位置同时设到所列端点。每个工况的实物量及产出分母重算，转换单位后重建原行列顺序的矩阵。仅强度变化不改变物理总表。'
          '按每层固定原准入表，不自动补入其他技术。near 在新最小偏离外加明示余量，原域可行则不加。prior 固定旧容差，可行性丧失时不推断产品下限。'
          '单项产量下限低于或等于比例尺的十亿分之一只作未检出。被遗漏的产品在共同可行见证中为零。条件变化不能证明某工艺实际使用。')
    if expected is not None:require(digest(expected)==digest(result),'nonreproducible endpoint study')
    return result

