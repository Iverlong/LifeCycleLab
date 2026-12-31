"""Assemble like-for-like physical comparisons, retaining uncertainty in the source boundary."""
from core.contract import require,convert,finite
from core.transfer import compatibility

# Explicitly allow structural zeros only for ingredients absent from a model recipe.
# Missing physical meters are normally a contract failure. Plain tea has zero fruit.
OPTIONAL_FLOWS={'tea','minor','sugar','coffee','rapeseed_oil','soy'}
LIMITED_ZERO={'juice_received':{'tea'},'single_strength':{'tea'}}
MEASURED={'juice_received','single_strength','plant_electricity','water','gas_purchased','raw_milk','grain_wet'}


def compare(lib,bundles,control,expected=None):
    out={};link={k:[]for k in bundles};families=set()
    for code,panel in sorted(control['panels'].items()):
        source=panel['source'];routes=panel['routes']
        require(source in lib.sources,'undocumented reference')
        for field in ('basis','locator','limitations'):require(lib.sources[source][field],'untraceable reference')
        values={};members=set();units={}
        denom=panel['reference'];basis='volume' if denom['unit']=='L' else 'product'
        basis_unit='L' if basis=='volume' else 'kg'
        base=convert(denom['amount'],denom['unit'],basis_unit)
        require(base>0.,'missing reference')
        for entry in panel['observations']:
            k=entry['channel']
            require(k not in units and k in (OPTIONAL_FLOWS|MEASURED),'unknown or repeated physical flow')
            units[k]='kWh'if k=='plant_electricity'else 'kg'
        for pid,rows in bundles.items():
            for case in rows:
                route=case['technology']['route']
                if route not in routes:continue
                members.add(pid);m=case['meters'];program=lib.programs[case['program']]
                def meter(k,unit):return convert(m[k],program['meters'][k]['unit'],unit)
                d=meter(basis,basis_unit);require(d>0.,'zero product basis')
                by={a['key']:a for a in case['terms']}
                point=values[case['case']]={}
                for k,u in units.items():
                    if k in OPTIONAL_FLOWS:
                        q=convert(by[k]['quantity'],by[k]['unit'],u) if k in by else 0.
                    elif route in LIMITED_ZERO.get(k,())and k not in m:q=0.
                    else:
                        require(k in m,'required meter absent')
                        q=meter(k,u)
                    point[k]=q/d
        record=out[code]=dict(design=panel,domain=sorted(members),count=len(values),unit=basis_unit)
        if not values:
            record.update(status='no_counterpart');continue
        target={}
        for e in panel['observations']:
            k=e['channel'];v=convert(e['total'],e['unit'],units[k])*finite(e['multiplier'])/base
            target[k]=dict(amount=v,scale=v,unit=units[k]+'/'+basis_unit)
        exp=None if expected is None else expected['controls'][code]['proof']
        z=compatibility(values,target,expected=exp)
        record.update(status='compatible' if z['joint']else 'conflict',proof=z)
        families.add(panel['family'])
        for pid in sorted(members):link[pid].append(code)
    tested=[k for k,v in out.items() if v['count']]
    fail=[k for k in tested if out[k]['status']=='conflict']
    coupled=[k for k in fail if all(v['inside'] for v in out[k]['proof']['marginal'].values())]
    result=dict(controls=out,products=link,coverage=dict(examined=tested,unmatched=sorted(set(out)-set(tested)),
         failures=fail,joint_only=coupled,families=sorted(families)),method=[
         '比对项目预期投入除以设计产出。每个模型换到同一实物分母，以产量份额非负且合计一为条件，所有被比指标使用同一混合比例。未进入配方的原料按该模型的结构零处理，非观测缺失补零。',
         '给予模型在全部已登记技术中混合的额外自由。若外包络仍不容纳该点，则不能按此口径直接移用。满足也只代表未排除。每列实物可由活动表与规则复算。同向量的多个案例共用一列，不以重复数量赋权。',
         'radius 是各项绝对偏差除以对应观测值后的最小最大值，不含抽样误差。枚举所有最小冲突集。若已知子集冲突则连带否决其超集。若全表相容则所有子集相容。按去掉某个观测使最小偏离下降的幅度与涉及冲突数排序，不推断可删掉真实用量。',
         '部分项目资料也用于设定工程范围，属于内在一致性检查，不构成独立预测验证。family 相同的稿件、线路和假设不可作独立样本。表内数字作点值，微小偏差须查舍入与投入损耗。'])
    if expected is not None:require(expected==result,'unreproducible reference analysis')
    return result
