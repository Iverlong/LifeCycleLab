"""Turn admitted organization facts into hypotheses. No sales weighting or product backfill."""
from decimal import Decimal as D
from math import fsum,isclose
import re
from core.contract import finite,name,require,convert
from core.portfolio import block,replay_block

MATERIALS={'塑料':'plastic','纸':'paper','纸张':'paper','玻璃':'glass','金属':'metal',
           'plastic':'plastic','paper':'paper','glass':'glass','metal':'metal'}
REPORT_UNITS={'plant_electricity':'MWh','useful_heat':'GJ','fuel':'GJ','volume':'m3','product':'t',
            'water':'t','municipal':'t','sewer':'t','raw_milk':'t','plastic':'t','paper':'t','metal':'t','glass':'t',
            'pack_gross':'t','food_inputs':'t','organic_residue':'t','gross_crop':'t'}
PATTERNS=[['product'],['group'],['tag.route'],['tag.pack'],['tag.storage'],
          ['product','switch.recipe'],['product','switch.package'],['product','switch.path'],
          ['tag.route','switch.recipe'],['tag.route','switch.path'],['switch.path'],['switch.package'],['switch.recipe']]


def denominator(total,value,step):
    t=D(str(total));v=D(str(value));q=D(str(step))/2
    require(t>0 and v>q>0,'nonpositive intensity')
    return [float(t/(v+q)),float(t/(v-q))]


def admitted(policy):
    """Recognize documented tables by fields, not by workspace or brand."""
    ix=policy['intake'];ctx=policy['context']
    facts=[];windows=[];checks=[];issues=[]
    period=ix['year'];sources=policy['references']
    def put(meter,amount,unit,location,why,refs):
        require(meter in REPORT_UNITS,'unsupported quantity')
        v=convert(amount,unit,REPORT_UNITS[meter])
        require(v>=0.,'negative observation')
        facts.append(dict(meter=meter,amount=v,unit=REPORT_UNITS[meter],source=refs,
                          location=location,conditions=why))
    tables=[]
    for k,t in ctx.items():
        if not isinstance(t,dict):continue
        years=re.findall(r'(?<!\d)\d{4}(?!\d)',k)
        if years and period not in years:continue
        sub=t.get(period,t)
        if not isinstance(sub,dict)or not set(sub)&{'water','packaging','energy','production'}:continue
        refs=sub.get('source_evidence_ids',[])
        if not refs or not set(refs)<=set(sources):
            issues.append(dict(key=k,reason='缺同一表的可用原件引用，不进入数值约束'));continue
        times=re.findall(r'(?<!\d)\d{4}(?!\d)',str(sub.get('period','')))
        if times and any(y!=period for y in times):
            issues.append(dict(key=k,reason='年度边界有异'));continue
        if not times and not years and period not in t:
            issues.append(dict(key=k,reason='未绑定期间'));continue
        loc=k+('/'+period if sub is not t else '')
        tables.append(dict(location=loc,period=period,sources=refs,boundary=str(sub.get('reporting_boundary','待核'))))
        water=sub.get('water') or {};pack=sub.get('packaging') or {};energy=sub.get('energy')or {}
        gas=sub.get('ghg')or {};production=sub.get('production')or {}
        if isinstance(production,dict)and production.get('qualified_output_t')is not None:
            qty=finite(production['qualified_output_t'])
            require(qty>0,'nonpositive denominator')
            windows.append(dict(bounds=[qty,qty],origin=loc+'/production/qualified_output_t',refs=refs))
        if isinstance(water,dict)and water.get('unit')in ('t','m³','m3'):
            U=water.get('withdrawal_total')
            for code,meter in [('withdrawal_total','water'),('municipal','municipal'),('wastewater_discharge','sewer')]:
                if water.get(code)is not None:
                    put(meter,water[code],'t',loc+'/water/'+code,'同一水表边界且按水密度1 t/m³，不给回用水再加新水。',refs)
            if U and water.get('withdrawal_per_t_qualified_output'):
                value=water['withdrawal_per_t_qualified_output']
                step=10.**D(str(value)).as_tuple().exponent
                windows.append(dict(bounds=denominator(U,value,step),origin=loc+'/water',refs=refs,
                         numerator=U,rate=value,display_step=step))
            if U and all(water.get(x)is not None for x in ('municipal','natural_sources')):
                checks.append(dict(table=loc+'/water',residual=U-water['municipal']-water['natural_sources']))
        if isinstance(gas,dict)and gas.get('reported_total_scope_1_2')and gas.get('intensity_t_co2e_per_t_qualified_output'):
            t=gas['reported_total_scope_1_2'];f=gas['intensity_t_co2e_per_t_qualified_output']
            step=10.**D(str(f)).as_tuple().exponent
            windows.append(dict(bounds=denominator(t,f,step),origin=loc+'/ghg',refs=refs,
                     numerator=t,rate=f,display_step=step))
        if isinstance(pack,dict)and pack.get('unit')in ('kg','t'):
            pieces=pack.get('by_material',{})
            for m,v in pieces.items():
                key=MATERIALS.get(m.lower())
                if v is not None and key:put(key,v,pack['unit'],loc+'/packaging/by_material/'+m,
                      '采购与实际消耗同口径且含报废。未将总量再作为独立观测。',refs)
                else:issues.append(dict(key=loc+'/packaging/'+m,reason='物料未定位或无数值，保留于加总核对'))
            if pieces and pack.get('total') and all(isinstance(v,(float,int))for v in pieces.values()):
                checks.append(dict(table=loc+'/packaging',residual=pack['total']-fsum(pieces.values())))
        if isinstance(energy,dict):
            if energy.get('purchased_electricity_MWh')is not None:
                bought=energy['purchased_electricity_MWh'];solar=energy.get('solar_consumption_MWh')
                threshold=bought+solar if solar is not None else bought
                put('plant_electricity',threshold,'MWh',loc+'/energy/purchased_electricity_MWh'+
                  (' + solar_consumption_MWh'if solar is not None else ''),
                  '购入与自发自用不重叠，外购分项不再加。若另有自发电或厂外用电需调整。',refs)
            if energy.get('purchased_steam_t')is not None or energy.get('natural_gas_Nm3')is not None:
                issues.append(dict(key=loc+'/energy',reason='原始气量、蒸汽吨需热值及状态参数。未在无换算证据时当作线体有效热。'))
    from collections import Counter
    counts=Counter(a['meter']for a in facts)
    clean=[a for a in facts if counts[a['meter']]==1]
    for k,n in counts.items():
        if n>1:issues.append(dict(key=k,reason='多个候选总表待核归属，不择优或叠加'))
    for x in checks:
        if abs(x['residual'])>1.e-7:issues.append(dict(key=x['table'],reason='分项和不等于总表，不进入绝对等式'))
    from .structured import measured
    return dict(tables=tables,measurements=clean,windows=windows,checks=checks,issues=issues,linked=measured(policy),
                method='反推分母时固定总数，按输入数值显示的最后一位作半格压力，忽略尾零和二次舍入会改变交集。只用于检验，不作为实绩。')


def analyze(items,bundles,lib,ledger,*,full=True):
    from .structured import branches
    main=_single(items,bundles,lib,ledger,full=full)
    extra=branches(ledger) if 'linked'in ledger else []
    if not extra:return main
    blocks=dict(main.get('blocks',{}))
    alternatives={}
    for descriptor,tables in extra:
        prefix=descriptor['id']
        trial=_single(items,bundles,lib,tables,full=full)
        alternatives[prefix]=dict(descriptor=descriptor,status=trial['status'],windows=tables['windows'],
                                  basis=trial.get('shape'),reason=trial.get('reason'))
        for key,block_ in trial.get('blocks',{}).items():
            ref=prefix+'_'+key
            require(ref not in blocks,'scope alias')
            blocks[ref]=dict(block_,premise=prefix,roster=key)
            if block_.get('other'):blocks[ref]['other']=prefix+'_'+block_['other']
    if not blocks:return dict(main,alternatives=alternatives)
    return dict(status='conditional',primary={k:v for k,v in main.items()if k!='blocks'},
         alternatives=alternatives,blocks=blocks,
         caveat='只按各自的期间、范围和观测层分别投影。若同范围分母窗口互斥，任何分支都不能支持全表共同解。非生产统计。')


def _single(items,bundles,lib,ledger,*,full=True):
    window=ledger['windows'];observed=ledger['measurements']
    if not window:return dict(status='no_denominator',reason='无同年同口径的合格产出量或可测试的分母，无法建立年度联合约束。')
    lo=max(v['bounds'][0]for v in window);hi=min(v['bounds'][1]for v in window)
    if lo>hi:return dict(status='conflicting_denominator',gap=lo-hi,reason='分母区间无交集，先核统计范围与显示精度。')
    if any(abs(v['residual'])>1e-7 for v in ledger['checks']):
        return dict(status='inconsistent_subtotals',reason='存在未对齐的合计与分项，须先核范围。')
    if not observed:return dict(status='no_meter',reason='未取得可叠加的同边界量表。')
    shape=dict(driver='product',scale=(lo+hi)*.5,low=lo,high=hi,unit='t')
    scopes={'dated':[k for k in bundles if items[k].labels['scope']=='dated'],'catalog':sorted(bundles)}
    if any(c['point'].get('evidence','catalog')!='catalog'for rows in bundles.values()for c in rows):
        scopes['supplemented']=sorted(bundles)
    out={};seen={}
    for layer,members in scopes.items():
        if not members:out[layer]=dict(status='empty');continue
        selection={k:[c for c in bundles[k]if layer=='supplemented'or c['point'].get('evidence','catalog')=='catalog']for k in members}
        cases=[c for v in selection.values()for c in v]
        token=tuple(sorted(c['case']for c in cases))
        if token in seen:
            out[layer]=dict(status='identical',other=seen[token]);continue
        seen[token]=layer
        eligible=[];suspended=[]
        for z in observed:
            key=z['meter'];v=z['amount']
            if not all(key in x['meters'] for x in cases):
                suspended.append(dict(key=key,reason='partial_measurement',target=v));continue
            if not any(x['meters'][key]>1.e-14 for x in cases):
                suspended.append(dict(key=key,reason='positive_total_but_no_technology'if v>0 else 'identically_zero',target=v));continue
            eligible.append(dict(key=key,unit=z['unit'],parts=[dict(meter=key)],low=z.get('low',v),high=z.get('high',v),
                normal=max(v,1.),elastic=v,source=z['source']))
        prior=dict(members=sorted(members),cases=len(cases),suspended=suspended,
             incompatible_by_absence=any(v['reason']=='positive_total_but_no_technology'for v in suspended))
        if not eligible:
            out[layer]=dict(**prior,status='no_shared_measurement');continue
        prior['status']='projected'
        if full:
            report=block(items,selection,lib,shape,eligible,PATTERNS,providers=True)
            prior.update(proof=report,verified=replay_block(report))
        else:
            from core.portfolio import compile_columns,problem
            from core.polytope import distance
            cols=compile_columns(items,selection,lib,shape['scale'],shape['unit'],shape['driver'])
            r,basis,one=problem(cols,shape,eligible)
            proof=distance(r)
            prior.update(error=proof['value'],elastic={k:float(a@[proof['solution'].get(j,0.)for j in r.labels])for k,a in basis.items()})
        out[layer]=prior
    return dict(status='conditional',shape=shape,blocks=out,
      caveat='仅检验假设同范围时是否能共存。缺失材料正总量导致完整解释失败时，另保留可表示子集上的结果。没有销量分配。目录扩域允许不同技术连续混合，不证明逐行可同时出售或生产。')


def supplement(ledger,extra):
    """Retain an extra data stratum instead of silently changing the reference denominator."""
    from core.denominator import reconcile
    displays=[];meters=[];sales=[]
    seen=set()
    for a in extra['facts']:
        typ=a['type'];k=a['key']
        require((typ,k)not in seen,'ambiguous supplementary observation')
        seen.add((typ,k))
        if typ=='intensity':
            require(a['unit']=='t','unknown denominator unit')
            displays.append(dict(id=k,amount=finite(a['amount']),rate=finite(a['rate']),multiplier=finite(a['multiplier']),
                           step=finite(a['step']),halfwidth=finite(a['halfwidth'])))
        elif typ=='meter':
            require(k in REPORT_UNITS and k not in [z['meter']for z in ledger['measurements']],'duplicate or unknown meter')
            q=convert(a['amount'],a['unit'],REPORT_UNITS[k]);require(q>=0.,'negative amount')
            meters.append(dict(meter=k,amount=q,unit=REPORT_UNITS[k],source=['annex/'+a['source']],location=a['locator'],conditions=a['basis']))
        elif typ=='revenue':
            require(finite(a['amount'])>0 and a.get('relation')in ('exact','upper'),'invalid sales')
            sales.append(a)
        else:raise ValueError('unsupported fact kind')
    ledger.update(annex_measurements=meters,diagnostics=reconcile(displays),revenue=sales,
                  annex_limits='主联算沿用工作区分母和表项。补充资料的全部率值另外检验，不因发现更易相容的舍入方式就改写主约束。')
    return ledger

def competitors(items,bundles,lib,ledger,study):
    """Measure the consequence of adding a held-out meter and an independent sales restriction."""
    from core.prices import pressure,replay
    from core.polytope import Region,distance
    from core.portfolio import compile_columns,problem
    if study['status']!='conditional':return {}
    result={}
    group={v['case']:items[k].group for k,z in bundles.items()for v in z}
    for scope,v in study['blocks'].items():
        if v['status']!='projected':continue
        model=v['proof'];shape=model['shape']
        ids=set(model['matrix']['labels'])
        g={k:group[k]for k in sorted(ids)}
        sales=ledger.get('revenue',[])
        test=pressure(model,sales,g)
        out=result[scope]=dict(sales=test,replay=replay(model,sales,g,test))
        if ledger.get('annex_measurements'):
            subset={k:[u for u in bundles[k]if u['case']in ids]for k in v['members']}
            cols=compile_columns(items,subset,lib,shape['scale'],shape['unit'],shape['driver'])
            bands=list(model['bands'])
            for z in ledger['annex_measurements']:
                q=z['amount'];m=z['meter']
                if not all(m in c['flows']for c in cols.values()):continue
                bands.append(dict(key=m,unit=z['unit'],parts=[dict(meter=m)],low=q,high=q,
                              normal=max(q,1.),elastic=q,source=z['source']))
            r,index,_=problem(cols,shape,bands)
            p=distance(r)
            out['additional']=dict(bands=bands,proof=p,initial=model['exact']['repair']['value'],
                                delta=None if not p['feasible']else p['value']-model['exact']['repair']['value'])
            if p['feasible']:
                require(out['additional']['delta']>=-1.e-8,'nesting')
                out['additional']['same_solution']={k:float(row@[p['solution'].get(s,0.)for s in r.labels])for k,row in index.items()}
    return result
