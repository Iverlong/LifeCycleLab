"""Disentangle plant water demand, equipment and rejection from food composition.

An identifiability probe only. No change to the production data set or the baseline.
"""
from .factory import LEVELS
from .transfer import OPTIONAL_FLOWS,LIMITED_ZERO
from core.contract import convert,require,digest
from core.decouple import Envelope,trials


def grouping(lib):
    groups={'cleaning':{},'machinery':{},'yield_loss':{}}
    inverse={'fuel/thermal_efficiency','line/motor','line/COP','waterice/COP'}
    for k in sorted(lib.parameters):
        if k.startswith(('river/yield/','washing/','wash/')):g='cleaning'
        elif k.startswith(('process/loss/',)):g='yield_loss'
        elif (k=='pump' or k.startswith(('drive/','drinks/temperature/','recovery/','line/','evap/','freezer/','ferment/','waterice/COP',
              'fuel/thermal_efficiency','milk/reception','milk/line','dairy/thermal/','coffee/roast','extract/supplement',
              'churning/hot','churning/electric','churning/storage','grain/mill','grain/holding'))):g='machinery'
        else:continue
        reverse=k.startswith(('river/yield/','recovery/'))or k in inverse
        groups[g][k]=[2,1,0]if reverse else [0,1,2]
    return groups


def normalized(key,q,normal,shift,high=None):
    return dict(key=key,low=q,high=q if high is None else high,normal=normal,elastic=shift)


def stress(lib,cases,controls,enterprise,expected=None):
    groups=grouping(lib);lookup={};targets={};sites={}
    for k,x in controls['controls'].items():
        if x['status']=='no_counterpart':continue
        source=x['proof']['target'];rows=[normalized('total',1.,1.,0.)]
        rows.extend(normalized(id,v['amount'],v['scale'],v['scale'])for id,v in sorted(source.items()))
        env=targets[k]=Envelope(groups,rows)
        for route in x['design']['routes']:
            lookup.setdefault(route,[]).append((env,x['unit'],source))
    by_case={}
    for k,v in enterprise.get('blocks',{}).items():
        if v['status']!='projected':continue
        study=v['proof'];shape=study['shape']
        require(not study['aux'],'need a direct physical observation')
        spec=[normalized('production',shape['low'],shape['scale'],0.,shape['high'])]
        for z in study['bands']:
            require(z['parts']==[dict(meter=z['key'])],'ambiguous measurement')
            spec.append(normalized(z['key'],z['low'],z['normal'],z['elastic'],z['high']))
        env=sites[k]=Envelope(groups,spec)
        for i in study['matrix']['labels']:by_case.setdefault(i,[]).append((env,shape,study['bands']))
    def consume(row,point,mask,m,q):
        pid=row['case'];route=row['technology']['route'];rule=lib.programs[row['program']]
        def meter(k,u):return convert(m[k],rule['meters'][k]['unit'],u)
        # Site equations use a variable total production constrained by the official denominator interval.
        for env,shape,bands in by_case.get(pid,()):
            out=meter(shape['driver'],shape['unit']);scale=shape['scale']
            env.add(pid,point,mask,[scale]+[meter(z['key'],z['unit'])/out*scale for z in bands])
        # Design reference comparisons have exactly one unit of normalized output.
        for env,unit,source in lookup.get(route,()):
            base=meter('volume'if unit=='L'else'product',unit)
            vector=[1.]
            for k,ref in sorted(source.items()):
                u=ref['unit'].split('/')[0]
                if k in OPTIONAL_FLOWS:
                    v=convert(q[k],lib.factors[rule['flows'][k]['source']]['unit'],u) if k in q else 0.
                elif route in LIMITED_ZERO.get(k,())and k not in m:v=0.
                else:v=meter(k,u)
                vector.append(v/base)
            env.add(pid,point,mask,vector)
    full=trials(lib,cases,groups,LEVELS,'recipe',consume)
    result=dict(grid=full,reference={},organization={},notes=[
      '这是额外的物量压力试验。对每个原生工况另遍历清洗和净水、设备和能耗、过程损失三个独立开关。每一轴都保留三档已用工程数值，绑定位置按 grid.bindings 执行，其他输入保持不变。重复点一并核对。没有新设排放强度、追加原生成果或更改任何单品基准。',
      '逐一重查物料平衡和程序域，基准工况的同档位置必须精确回放。用全部释放子集分别重求物量最小松弛。每一列为按单位产出换算后的物量，分母和允许进入的观测表均不变。support 保存非零权重的来源工况及新轴位置，数值证书可由原始程序流重新生成。',
      '企业的可表示表项和异厂参照在各自原始范围内独立重算。若解除联动即可恢复相容，原矛盾依赖设计关联。反之只说明所释放的范围仍不足，不能认定缺少哪种实际工艺。'])
    for layer,envs in [('reference',targets),('organization',sites)]:
        for k,q in sorted(envs.items()):
            r=q.inspect(expected[layer][k]['subsets']if expected is not None else None)
            old=(controls['controls'][k]['proof']['radius']if layer=='reference'else
                  enterprise['blocks'][k]['proof']['exact']['repair']['value'])
            require(abs(r['initial']-old)<=1.e-7,'initial observation mismatch')
            result[layer][k]=r
    if expected is not None:require(digest(result)==digest(expected),'disconnected released model')
    return result
