"""Smallest one-meter boundary correction allowing a particular group to vanish.

The direction refers to the modeled requirement relative to the external aggregate.
A lower or higher total is a scenario, not a measurement or a verified cause.
"""
import numpy as np
from .polytope import Region
from .contract import require,digest,tag


def frontier(model,previous=None):
    region=Region.load(model['matrix'])
    base=model['corridor']or model['exact']
    targets={k:one for k,one in base['scores'].items() if one['needed']}
    regions={'fixed':0.}
    if model['radius']>0.:regions['near']=model['radius']
    rows={};codes={}
    for t in model['bands']:
        if t['elastic']<=0.:continue
        for sign,d in [('-','less'),('+','more')]:
            label=t['key']+sign
            if label in region.keys:rows[label]=dict(meter=t['key'],sign=d,unit=t['unit'],scale=t['elastic'])
    # Zero slack for every observational row except the one named. Constraints are
    # one-sided. If a wider lower bound suffices, the original upper bound still holds.
    def construct(allow,radius):
        r=Region([*region.labels,'~gap'])
        for k,a,y,s in zip(region.keys,region.rows,region.rhs,region.relax):
            r.row(k,np.r_[a,-s if k==allow else 0.],y+radius*s)
        return r
    def test(area,mask,stored):
        z=area.extend()
        if mask is not None:z.row('~excluded',np.r_[mask,0.],0.)
        objective=z.unit('~gap')
        ans=z.solve(objective) if stored is None else stored
        error=z.verify(ans,objective)
        return ans,error
    out={};bad=[];masks={};shared={}
    for key in sorted(targets):
        members=tuple(sorted(model['groups'][key]))
        if members not in shared:shared[members]=tag('sub',members)
        codes[key]=shared[members]
    for members,key in shared.items():
        subset=set(members)
        if set(region.labels)<=subset:bad.append(key)
        else:masks[key]=np.array([float(i in subset)for i in region.labels])
    for label,radius in regions.items():
        prev=(previous or {}).get('domains',{}).get(label,{})
        overall={};trials={key:{}for key in masks};errors=[];omitted=0
        for axis in sorted(rows):
            item=rows[axis]
            r=construct(axis,radius)
            start=prev.get('unrestricted',{}).get(axis)
            full,error=test(r,None,start)
            errors.append(error);overall[axis]=full
            if not full['feasible']:
                # Contradiction in the larger domain certifies it in all its subdomains.
                omitted+=len(masks);continue
            for key,mask in masks.items():
                saved=prev.get('queries',{}).get(key,{}).get(axis,{}).get('proof')
                result,error=test(r,mask,saved);errors.append(error)
                z=dict(proof=result)
                if result['feasible']:
                    gap=max(0.,result['value'])
                    require(gap>=full['value']-1.e-7,'negative marginal change')
                    z.update(fraction=gap,amount=item['scale']*gap,
                             increment=max(0.,gap-full['value']))
                trials[key][axis]=z
        cuts={}
        for key,column in trials.items():
            poss=[axis for axis,t in column.items()if t['proof']['feasible']]
            cuts[key]=sorted(poss,key=lambda axis:(column[axis]['fraction'],axis))
        out[label]=dict(radius=radius,queries=trials,unrestricted=overall,order=cuts,
            count=len(rows)*len(masks),monotone=omitted,checks=len(errors),maximum=max(errors,default=0.))
    record=dict(domains=out,keys=codes,all_columns=sorted(bad),axes=rows,unscalable=[v['key']for v in model['bands']if not v['elastic']])
    if previous is not None:require(digest(record)==digest(previous),'boundary stress does not replay')
    return record


def sensitivity(organization,expected=None):
    result={}
    for key,v in sorted(organization.get('blocks',{}).items()):
        if v['status']!='projected':continue
        prior=expected['layers'][key] if expected is not None else None
        result[key]=frontier(v['proof'],prior)
    z=dict(layers=result,notes=[
        '对原有准入域中不能整组删除的每组工况，保持产量窗与其余表项不变，每次只改变某一表的一边，求足以去掉该组的最小额外变化。仅在可表示表量范围内讨论。全体列同时禁止时，正的产量下界直接给出矛盾。',
        'fixed 保持其余原始上下界。near 保持其余表项原定容差，在已放宽一侧继续扩展。less 允许进入模型的量小于原下界，more 允许大于原上界。分母为该表预先确定的弹性尺度。amount 为需变化的实物量，increment 为与未删组的相同单边试验相比的额外比例。',
        '一个表项的变化可能来自口径、统计或工艺。数值只给出需核查的阈值，不能指认实际来源。若未删组时已不相容，删除只会缩小可行集合。所有精确同列集合共用一个检验，不将分组结果相加。'])
    if expected is not None:require(digest(z)==digest(expected),'boundary register incomplete')
    return z
