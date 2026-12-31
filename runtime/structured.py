"""Field-driven observations for workspaces using linked tables.

Only approved numeric fields are extracted. No automatic join by company, source
identifier, region, line order or a similarity score for boundary descriptions.
"""
from datetime import date
from decimal import Decimal
import re
from .workspace import BLOCKED,words
from core.contract import require,tag,finite,convert


def step(x):return float(Decimal('1').scaleb(Decimal(str(x)).as_tuple().exponent))


def period(v,year):
    if isinstance(v,dict):
        return str(v.get('start'))==year+'-01-01'and str(v.get('end'))==year+'-12-31'
    return str(v).strip()in [year,year+'年']


def measured(work):
    ctx=work['context'];known=work['references'];year=work['intake']['year']
    scopes={};omitted=[];gaps=[]
    for n,ref in enumerate(ctx.get('shared_facts')or []):
        if not isinstance(ref,dict)or not set(ref)&{'withdrawal','grid_electricity','scope_1_plus_2','wood_and_paper','qualified_output_t'}:continue
        label='shared_facts/'+str(n)
        ids=words(ref.get('source_evidence_ids'))
        if not ids or not set(ids)<=set(known)or BLOCKED.search(str(ref)):
            omitted.append(dict(origin=label,reason='unavailable'));continue
        if not period(ref.get('valid_period'),year):
            omitted.append(dict(origin=label,reason='other_or_unknown_period'));continue
        boundary=ref.get('scope')
        if not isinstance(boundary,str)or not boundary.strip()or not ref.get('locator'):
            omitted.append(dict(origin=label,reason='no_boundary_or_locator'));continue
        x=tag('bank',year,boundary)
        d=scopes.setdefault(x,dict(boundary=boundary,year=year,observations=[],windows=[],checks=[],sources=[],
                   skipped=[],nonadditive=[]))
        loc=dict(location=label,locator=ref['locator'],source=ids,allocation=ref.get('allocation_basis'))
        d['sources'].append(loc)
        def ratio(code,amount,multiplier,value,units,what,source_field):
            if not value or not isinstance(value,dict)or value.get('unit','').replace(' ','')not in units:
                d['skipped'].append(dict(field=code,reason='unknown_intensity_unit'));return
            intensity=finite(value['value'])
            q=step(value['value'])/2.
            w=step(ref[source_field])/2.
            require(amount>w>0 and intensity>q>0,'invalid ratio')
            low=(amount-w)*multiplier/(intensity+q);high=(amount+w)*multiplier/(intensity-q)
            d['windows'].append(dict(origin=code,refs=ids,bounds=[low,high],basis=what,
                amount=amount,factor=multiplier,rate=intensity,unit=value['unit'],resolution=[2*w,2*q],
                conditions='按分子和比率的末位各扩半格计算闭包。源数据可能丢失尾零，端点相接不能单凭闭包认定同分母。'))
        def add(m,q,unit,condition,*,extra=0.):
            q=finite(q);extra=finite(extra)
            require(q>=0. and extra>=0.,'negative quantity')
            d['observations'].append(dict(meter=m,amount=q,unit=unit,source=ids,location=label,
                conditions=condition,low=q,high=q+extra))
        unit=str(ref.get('unit','')).strip()
        if 'qualified_output_t'in ref:
            q=finite(ref['qualified_output_t']);require(q>0,'nonpositive output')
            d['windows'].append(dict(origin='product',refs=ids,bounds=[q,q],basis='同范围合格产量'))
        if 'withdrawal'in ref and unit in ('t','m3','m³'):
            q=finite(ref['withdrawal'])
            add('water',q,'t','新水量，1 m³ 估作 1 t，含公用设施。')
            if 'discharge'in ref:
                z=finite(ref['discharge'])
                add('sewer',z,'t','仅当入站量对应出界排放，处理损耗、回用、独立清排与跨表均可使假设不成立。')
                if 'consumption'in ref:
                    c=finite(ref['consumption'])
                    d['checks'].append(dict(what='withdrawal-consumption-discharge',residual=q-c-z))
            ratio('withdrawal',q,1.,ref.get('water_intensity'),{'t/t产品','m³/t产品','m3/t产品','t/t'},
                  '若水强度的分子为总取水、分母为同边界产品吨。耗水、取水和排放不能叠加。','withdrawal')
        if 'grid_electricity'in ref and unit in ('MWh','kWh'):
            q=convert(ref['grid_electricity'],unit,'MWh')
            z=convert(ref.get('solar_generation',0.),unit,'MWh')
            add('plant_electricity',q,'MWh','购入量用作下界。发电量仅用于构造自用上界，假设无其他自发电或转供。',extra=z)
            d['nonadditive'].append('直接与间接能源和可再生与非可再生是不同拆分。天然气、外购蒸汽及自产蒸汽不能在未核热效率和排重前折算为车间有效供热。')
        if 'scope_1_plus_2'in ref:
            mult={'万吨CO2e':1.e7,'tCO2e':1.e3,'吨CO2e':1.e3,'kgCO2e':1.}.get(unit.replace(' ',''))
            if mult:
                q=finite(ref['scope_1_plus_2'])
                ratio('operational',q,mult,ref.get('combined_intensity'),{'kgCO2e/t产品','kgCO2e/t'},
                      '若披露的运营排放强度和总量同范围，仅反推共同物量。不将运营强度充当产品排放因子。','scope_1_plus_2')
                if 'scope_1'in ref and 'scope_2_location_based'in ref:
                    d['checks'].append(dict(what='scope_1_plus_2-components',
                                         residual=q-finite(ref['scope_1'])-finite(ref['scope_2_location_based'])))
        if 'wood_and_paper'in ref:
            d['nonadditive'].append('纸与木材合列，没有木材分表。包装统计范围需单独对齐，不与工厂生产的能源水量自动合并。')
            if all(m in ref for m in ('plastic','wood_and_paper','metal','glass','total')):
                d['checks'].append(dict(what='pack_total-components',residual=finite(ref['total'])-sum(
                    finite(ref[m])for m in ('plastic','wood_and_paper','metal','glass'))))
    # A separate issuer's disclosure is retained only as a boundary warning. No cross-period numeric join.
    for i,entry in enumerate(ctx.get('disclosures_D')or []):
        if not isinstance(entry,dict) or not isinstance(entry.get('metrics'),dict):continue
        code=entry.get('id')
        if code not in known or BLOCKED.search(str(entry)):continue
        years=sorted(set(re.findall(r'(?<!\d)\d{4}(?!\d)',entry.get('title',''))))
        reason=('outside_reference_period' if years and year not in years else 'issuer_and_denominator_not_bound')
        gaps.append(dict(location='disclosures_D/'+str(i),source=code,title_years=years,
                      reason=reason,limits=entry.get('limitations'),
                      fields=sorted(k for k,v in entry['metrics'].items()if isinstance(v,(int,float))and not isinstance(v,bool))))
    for k,t in scopes.items():
        if any(abs(v['residual'])>1.e-7 for v in t['checks']):t['status']='inconsistent_subtotals'
        elif len(set(v['meter']for v in t['observations']))!=len(t['observations']):t['status']='duplicate_rows'
        elif not t['windows']or not t['observations']:t['status']='no_joint_basis'
        else:
            a=max(x['bounds'][0]for x in t['windows']);b=min(x['bounds'][1]for x in t['windows'])
            t['intersection']=[a,b];t['gap_t']=max(0.,a-b)
            t['status']='eligible' if a<b or a==b and all(x['bounds'][0]==x['bounds'][1] for x in t['windows'])else 'conflict'
    return dict(scopes=scopes,omitted=omitted,disclosures=gaps,
             interpretation='同一期间和逐字相同的组织范围才组合为一组条件。仅作相容性检验，缺少实际生产归属不得据此配给单品。')


def branches(ledger):
    """All candidate denominators or none. No parameter tuning to recover feasibility."""
    out=[]
    for ident,book in ledger['linked']['scopes'].items():
        if book['status']not in ('conflict','eligible'):continue
        partitions=[book['windows']]if book['status']=='eligible'else [[r]for r in book['windows']]
        for subset in partitions:
            sid=tag('premise',ident,subset)
            origin=[x['origin']for x in subset]
            memo='，'.join(origin)
            descriptor=dict(id=sid,sources=book['sources'],scope=book['boundary'],parent=ident,
                    interpretation='全目录的可用工艺构成候选外包络。允许部分技术不生产。不视为全部行均在报告范围，候选范围不全可能缩小可行域。',
                    source_windows=origin,reason='分母有冲突，单独使用 '+memo if book['status']=='conflict'else '同组共同分母')
            out.append((descriptor,dict(measurements=book['observations'],windows=subset,checks=book['checks'])))
    return out

