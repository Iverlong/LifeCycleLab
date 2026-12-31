"""Decision cards and narrowly scoped, executable claims derived from numerical records."""
from collections import defaultdict,Counter
from dataclasses import asdict
from math import fsum
from core.contract import require,tag


def summarize(case,items,profiles,gaps,bundles,coverage,science,prop,challenge,interval,trace):
    rows=case['catalog'];active=list(items);models=sum(map(len,bundles.values()))
    reference=[c for v in bundles.values()for c in v if c['reference']]
    trials=challenge['pairs'];matched=[p for p in trials.values() if p['same_switches']]
    scores=challenge['products']
    return dict(rows=len(rows),completed=len(active),gaps=len(gaps),models=models,
        planned=sum(z['planned']for z in coverage.values()),excluded=sum(len(z['excluded'])for z in coverage.values()),
        reference=len(reference),specifications=sum(v['explicit']for v in profiles.values()),
        covered_by_catalog_year=sum(v['annual']for v in rows.values()),
        supplemented_year_only=sum(bool(v.get('supplement_dated'))and not v['annual']for v in rows.values()),
        terms=sum(len(x['terms'])for z in bundles.values()for x in z),
        vectors=len({v['inventory']for v in reference}),technologies=len({v['route']for v in profiles.values()}),
        reference_counts=dict(Counter(v['unit']for v in reference)),
        routes=dict(Counter(v['route']for v in profiles.values())),
        interventions=prop['calls'],deliberate_failures=sum(len(t['invalid'])for z in prop['experiments'].values()for t in z['tests'].values()),
        stable=sum(v['stable']for v in scores.values()),pairs=len(trials),
        shared_flips=sum(p['common_factors']['reversible']for p in trials.values()),
        linked_pairs=len(matched),linked_flips=sum(p['same_switches']['reversible']for p in matched),
        unrestricted_flips=sum(p['independent']['reversible']for p in trials.values()),
        reconciled=len(trace),max_error=max((a['max_residual']for a in trace.values()),default=None),
        ledger=interval['status'],outside_comparable=sum(bool(v)for v in science['comparisons'].values()))


def groups_of_interest(interval,pid):
    out={}
    for scope,s in interval.get('blocks',{}).items():
        if s.get('status')!='projected':continue
        proof=s['proof'];v=proof.get('corridor')or proof['exact']
        if pid not in proof['exposure']:continue
        particular=[];shared=[];trivial=[]
        for k in proof['affected'].get(pid,[]):
            desc=proof['descriptions'][k];result=v['scores'][k]
            if len(proof['groups'][k])==s['cases']:
                trivial.append(k);continue
            a=dict(group=k,attributes=desc,
                conditional_minimum=result['min_fraction']*proof['shape']['scale'],
                more_relative_room=result['incremental_error'])
            if 'product'in desc:particular.append(a)
            else:shared.append(a)
        boundary=proof['exposure'][pid]
        out[scope]=dict(min=boundary['minimum'],max=boundary['maximum'],own=particular,
                    shared=shared,universal=trivial,scope=proof['conclusion'],tolerance=proof['radius'],
                    excluded_meters=[x['key']for x in s['suspended']])
    return out


def cards(work,items,profiles,gaps,B,C,lib,prop,challenge,org,outside,shifts=None,controls=None,limits=None,free=None):
    pairs=defaultdict(list);vectors=defaultdict(list)
    for k,v in sorted(challenge['pairs'].items()):
        pairs[v['left']].append(k);pairs[v['right']].append(k)
    for pid,rows in B.items():
        for c in rows:
            if c['reference']:vectors[c['inventory']].append(pid)
    records={}
    for pid,row in work['catalog'].items():
        if pid in gaps:
            records[pid]=dict(id=pid,label=row['name'],status='unresolved',reason=gaps[pid],
                       requested=[gaps[pid],'补充有日期的品类、物态和单件规格，再检查适配器边界。']);continue
        base,=[x for x in B[pid]if x['reference']]
        sig=base['inventory']
        pref=challenge['products'][pid];priorities=prop['ranking'].get(pid,[])
        flags=profiles[pid]['flags'].copy()
        tasks=[]
        if not row['annual']:tasks.append('核对年度、市场与货号，标出重叠记录，不能按目录行数分配销量。')
        if not profiles[pid]['explicit'] or profiles[pid]['pack_source']!='标识推断':
            tasks.append('拍摄单件正背标、净含量与生产批次，查包材清单、外箱摊量和破损退料。')
        enterprise=groups_of_interest(org,pid)
        for scope,z in enterprise.items():
            exact=z['scope']=='exact'
            for hit in z['own']:
                attr=hit['attributes']
                codes={k:v for k,v in attr.items()if k!='product'}
                if not codes:continue
                choice='，'.join(k+'='+v for k,v in codes.items())
                basis='当前约束' if exact else '相对容差'+format(z['tolerance'],'.4%')
                tasks.append(f"{scope} 层在{basis}下，{choice} 这一组至少承载 {hit['conditional_minimum']:,.1f} 吨。核实同年有效产能、运行小时和工艺分表。若上限更低，重跑这一整层。")
                if 'switch.recipe'in attr or 'switch.path'in attr:
                    tasks.append('查工艺记录与管线图，将配料、浓水、清排、回用和市政分表按工段区分，再核对生产与公用设施能耗。')
                if 'switch.package'in attr:tasks.append('索取各包装物采购、在库、外包和报废的进出账。分开核对厂内成型与供应商用电。')
            actionable=[h for h in z['shared'] if any(v.startswith('switch.')for v in h['attributes'])]
            if actionable:
                hit=actionable[0]
                group='，'.join(f"{k}={v}"for k,v in hit['attributes'].items())
                tasks.append(f"{scope} 层在容差 {z['tolerance']:.4%} 下，共享组 {group} 至少需 {hit['conditional_minimum']:,.1f} 吨。只核整组工单、产能和可替代的同类品。不可把组下限记到本款。")
        def entry(k):
            role,id=k.split('/',1)
            return lib.parameters[id]if role=='parameter'else lib.factors[id]
        for role in ('parameter','factor'):
            best=next((u for u in priorities if u['id'].startswith(role+'/')and u['relative']>1.e-10),None)
            if not best:continue
            what=entry(best['id']);label=what['label']
            if what.get('prompt'):tasks.append(what['prompt'])
            elif role=='factor':tasks.append('查'+label+'的供应商工艺、年份、产地、分配与上游边界。更换强度后同步复算所有引用工况。')
            else:tasks.append('用同批次称量、工单或表计核查'+label+'，单位 '+what['unit']+'。将工况登记值与可接受范围分开。')
        comparisons=pairs[pid];flip={'shared':[],'matched':[],'independent':[]}
        for k in comparisons:
            pair=challenge['pairs'][k]
            for label,scenario in [('shared','common_factors'),('matched','same_switches'),('independent','independent')]:
                if pair[scenario] and pair[scenario]['reversible']:flip[label].append(k)
        if flip['shared']or flip['matched']:
            tasks.append('先查同功能量的配对批次。用同一供应系数重放比较反例，分开记录共同变动和单品差异。')
        if len(vectors[sig])>1:flags.append('基准采购与排放向量重合，不支持细分差异')
        if not pref['stable']:flags.append('首项可能更换或并列')
        if any(v['scope']!='exact'for v in enterprise.values()):flags.append('企业约束原域有冲突，下限仅对注明放宽量成立')
        if any(v['excluded_meters']for v in enterprise.values()):flags.append('企业观测未全部进入可表示子集')
        o=outside['comparisons'][pid]
        attention=sorted(k for k,v in o.items()if base['case']in v['outside'])
        if attention:tasks.append('基准值超出外部参照。先复核生产边界、原料或成品分母和厂务范围，禁止用参照替换操作值。')
        if any(v['scope']!='exact' for v in enterprise.values()):
            tasks.append('先核对总表是否包含办公、外购半成品、代工、仓储、外销或往年结转。未对齐前，删除检验不能识别实际产量。')
        reactions={}
        for layer,t in sorted((shifts or {}).get('scopes',{}).items()):
            trials=t['effect']['members'].get(pid,[])
            if not trials:continue
            reactions[layer]=dict(responses=len(trials),worst=trials[:6],
                disappear=sum(y['removes']for y in trials),appear=sum(y['creates']for y in trials))
            event=trials[0];p=entry(event['id'])
            zone='原容差内'if event['domain']=='prior'else '新最小偏离附近'
            stage='低端' if event['level']=='low' else '高端'
            tasks.append(f"{layer} 层的{p['label']}统一取{stage}，在{zone}，本行条件下限从 {event['old']:,.2f} 变为 {event['new']:,.2f} 吨。首先复核共用参数在各厂是否可共用。")
            if p.get('prompt'):tasks.append(p['prompt'])
        if reactions:flags.append('产品下限随共用参数变化，不可当成已证销量')
        checks=(controls or {}).get('products',{}).get(pid,[])
        warnings=[];asked=set()
        for code in checks:
            z=controls['controls'][code]
            if z['status']!='conflict':continue
            warnings.append(code)
            test=z['proof'];d=z['design']
            key=test['ranking'][0]
            if (d['family'],key)in asked:continue
            asked.add((d['family'],key))
            tasks.append(f"工艺对照《{d['title']}》的整组假设不相容，最小偏离 {test['radius']:.3%}。优先核实 {key} 的采购或表计范围，再核实其余联合投入的同期数量。不是对本款的实测。")
        if warnings:flags.append('同类工艺的联合投入不能直接照搬，查明边界或技术差异')
        margin={}
        for layer,stats in sorted(enterprise.items()):
            info=(limits or {}).get('layers',{}).get(layer)
            if not info:continue
            for band,report in sorted(info['domains'].items()):
                candidates=[]
                for field in ('own','shared'):
                    for hit in stats[field]:
                        code=info['keys'].get(hit['group'])
                        options=report['order'].get(code)
                        if not options:continue
                        axis=options[0];q=report['queries'][code][axis]
                        candidates.append(dict(kind=field,group=hit['group'],axis=axis,ref=code,
                            fraction=q['fraction'],amount=q['amount'],attributes=hit['attributes']))
                if not candidates:continue
                # One precise link per product and layer. All feasible and infeasible cases remain in the proof.
                best=min(candidates,key=lambda t:(t['kind']!='own',t['fraction'],t['group']))
                margin.setdefault(layer,{})[band]=best
                if band=='fixed':
                    meta=info['axes'][best['axis']]
                    direction='减少' if meta['sign']=='less' else '增加'
                    label='，'.join(k+'='+v for k,v in sorted(best['attributes'].items()))
                    tasks.append(f"{layer} 层保持其余可表示原表不变。若 {meta['meter']} 的模型归属可{direction} {best['amount']:,.2f} {meta['unit']}，存在不依赖 {label} 整组的方案。查该表的计量点及范围，不按单款分摊。")
        for key in checks:
            released=(free or {}).get('reference',{}).get(key,{}).get('minimal_releases',[])
            if released:
                flags.append('外部工程对照的相容性取决于参数是否联动')
                tasks.append('取同批次配料、灌装损失、清洗和用电记录。检查工况联动能否由工单支持，不得只取各自最优档。')
        records[pid]=dict(id=pid,status='screen',meter_dependence=margin,analogues=checks,analogue_conflicts=warnings,label=row['name'],unit=base['unit'],coupled=reactions,
            reference=base['case'],score=base['impact'],intensity=base['intensity'],basis=base['equivalent_unit'],
            point_range=[min(c['impact']for c in B[pid]),max(c['impact']for c in B[pid])],
            vectors=vectors[sig],claims=['scope','closure','linearity'],cases=len(B[pid]),
            technical=profiles[pid],leader=pref['reference'],stable=pref['stable'],priority=pref['minimax'],
            adverse=pref['choices'][pref['reference']],enterprise=enterprise,
            sources_used=sorted(set(row['sources'])),probes=priorities[:8],
            outside_reference=attention,pairs=comparisons,flips=flip,
            requested=list(dict.fromkeys(tasks)),flags=list(dict.fromkeys(flags)))
    return records


def overview(summary,workspace,org,challenge,prop,book,items,other,lock,shifts=None,controls=None,limits=None,free=None):
    s=summary
    claims={
      'scope':f"本期以整个输入目录为母集。{s['rows']} 行中 {s['completed']} 行具有可运行的厂门技术模型。只有 {s['specifications']} 行采用可解析的单件净量，目录中明确标示当年单品且引用可用的有 {s['covered_by_catalog_year']} 行。基准按功能单位及供应端数量归并得 {s['vectors']} 组，不据此推断全年实际商品或销量。",
      'closure':f"登记 {s['planned']} 个工况，计算 {s['models']} 个，按规则排除 {s['excluded']} 个。逐项物料约束、气候贡献及 {s['reconciled']} 个天工端口模型均有回放记录，最大数值绝对差 {s['max_error']:.4g}。单位当量与分气体分列。",
      'linearity':f"在所列工况和共同供应强度上下限内，{s['stable']} 行有严格不变的首要服务。共 {s['pairs']} 对工艺用途与功能量组别相同的记录，固定基准工况仅改变共用强度时，有 {s['shared_flips']} 对可严格反向。允许双方各选登记点时为 {s['unrestricted_flips']} 对，未将此扩域当作实物一定可达。",
      'propagation':f"单次干预一个登记变量，在全部引用位置统一置于低或高端，完成 {s['interventions']} 次工况重算或供应强度核算。违反计算域的局部响应有 {s['deliberate_failures']} 次。来源依赖、最大响应和不受影响对照按程序位置回查。",
    }
    if org['status']=='conditional':
        for k,z in org['blocks'].items():
            if z.get('status')!='projected':continue
            p=z['proof'];seen=p.get('corridor')or p['exact']
            minimum=p['exact']['repair']['value']
            note=('原域存在联合解。'if p['compatible']else
                f"原域不相容，最小共同最大相对偏离为 {minimum:.6%}。另宽放 {p['additional_tolerance']:.6%} 后检查条件承载下限。")
            absence='原表正总量无技术列，完整解释失败。'if z['incompatible_by_absence']else ''
            claims['joint_'+k]=f"{k} 层包括 {len(z['members'])} 行、{z['cases']} 个工况。{absence}对可表示的 {len(p['bands'])} 项表量，{note}覆盖 {len(p['groups'])} 个分组与 {p['singleton']['checked']} 个单点的移除检验。所有下限仅约束给定技术集合。"
    else:
        claims['ledger_gap']=org.get('reason','缺失同边界组织数据。')
    details={}
    if book['diagnostics']:
        info=book['diagnostics']
        a=info['fixed']['nearest'];b=info['rounded']['nearest'];c=info['fixed']['one_extra_place']
        def status(test):
            return ('可相交' if test['compatible'] else f"不相交，相差 {test['gap']:,.2f} 吨")
        intro=f"补表 {len(a['ranges'])} 个比率若共享合格吨分母，按各项末位四舍五入，固定分子时{status(a)}，考虑登记的分子显示宽度时{status(b)}。"
        alternative=f"若固定分子，先多保留一位再按报表精度舍入，{status(c)}。"
        if 'verified'in c:alternative+=f"例如 {c['verified']['hypothesis']:,} 吨可逐项重现。"
        claims['rounding']=intro+alternative+'未确认实际舍入政策，保留工作区主约束。'
    for k,v in sorted(other.items()):
        txt=[]
        if 'additional'in v:
            a=v['additional']
            if a['proof']['feasible']:
                txt.append(f"增加有可比记录的表计后，最小共同最大偏离为 {a['proof']['value']:.5%}。")
            else:txt.append('增加补表后约束无可行解。')
        sales=v['sales']
        if sales['status']=='tested':
            a=sales['last_excluded'];b=sales['first_supported']
            txt.append('假设产销相等、各品类收入同边界，在原有容差范围内单独检验单位质量净价之比。')
            t=sales['direct'].get('minimum_estimate')
            if t is not None:txt.append(f"变量代换直接得到所需最小净价倍数约 {t:,.5f}。")
            if a:txt.append(f"最大比值上限为 {a['ratio']:.8f} 时无解。")
            if b:txt.append(f"上限为 {b['ratio']:.8f} 时有解。")
            txt.append('价格检验未叠加补表，缺库存与外购数据，不能视为实价或销量。')
        if txt:details[k]=''.join(txt)
    linked=book.get('linked',{})
    warning=[]
    for h,v in sorted(linked.get('scopes',{}).items()):
        if v['status']=='conflict':
            warning.append(f"{v['boundary']} 同范围分母窗口不相交或仅接触，相差 {v['gap_t']:,.1f} 吨。若总数与强度不能共享分母，分支仅测试单个前提，不能接受全部前提。")
    if linked.get('disclosures'):
        warning.append(f"{len(linked['disclosures'])} 份总表缺少同年或同一主体的产品归属关系，不按市场外推。")
    if warning:claims['premises']=''.join(warning)
    notes=[]
    for layer,v in sorted((shifts or {}).get('scopes',{}).items()):
        n=sum(v['coverage'].values());sx=v['coverage'].get('solved',0)
        notes.append(f"{layer} 层登记 {n} 个参数端点，有 {sx} 个改变可表示表项的约束矩阵。其中 {len(v['effect']['exact'])} 个在该子集找到不放宽总表的解，{len(v['effect']['members'])} 行的单品下限在至少一个可比范围内改变。")
    if notes:
        claims['coupled']=''.join(notes)+'这些均为条件反例。同一参数全局钳制到一个端点，未证明任意两个端点能够同时实现。'
    if controls:
        x=controls['coverage']
        note=f"本轮配置的 {len(controls['controls'])} 组投入对照中，有 {len(x['examined'])} 组存在可比工艺，涉及 {len(x['families'])} 个项目。有 {len(x['failures'])} 组不能由同一组非负产量份额解释，其中 {len(x['joint_only'])} 组的各项单独均可达。"
        if x['failures']:
            worst=max(x['failures'],key=lambda k:controls['controls'][k]['proof']['radius'])
            q=controls['controls'][worst]
            note+=f"最大冲突为 {q['design']['title']}，各项至少需要共同容许 {q['proof']['radius']:.4%} 的相对偏差。"
        claims['analogues']=note+'给定登记工艺、外部资料的分母与项目边界才有此判断。多稿和相同项目非独立样本，且部分输入也用于工程设定，不支持独立预测声明。'
    if limits and limits['layers']:
        txt=[]
        for name,rec in sorted(limits['layers'].items()):
            t=rec['domains']['fixed'];n=sum(bool(v)for v in t['order'].values())
            txt.append(f"{name} 层对 {len(t['order'])} 组非空且非全体的不同必要列集合做单边变化挑战，{n} 组存在只改变一项表量就能去掉该组并同时满足其余可表示原表的解。")
        claims['boundaries']=''.join(txt)+'必要性只在原准入容差与技术集合内定义。同一列集合的别名仅计一次。'
    if free:
        p=free['grid']
        tests={k:v for k,v in free['reference'].items() if v['minimal_releases']}
        txt=[f"另外按原生工况分别遍历三项独立工艺开关，登记 {p['expected']} 个物量组合，{p['valid']} 个通过输入域及平衡检查。解除部分或全部绑定可以使 {len(tests)} 组原先冲突的工程对照恢复相容。"]
        for name,v in sorted(free['organization'].items()):
            txt.append(f"{name} 层可表示表项的最小共同相对偏离由 {v['initial']:.5%} 到 {v['expanded']:.5%}。")
        claims['release']=''.join(txt)+'这里允许多种技术混合。额外试验只用于物量关系，没有新增原生气候核算，也未将转为相容当成现场验证。'
    if details:claims['additional']=' '.join(k+' 层'+v for k,v in sorted(details.items()))
    return dict(summary=s,statements=claims,source_lock=lock,enterprise_period=workspace['intake']['year'],
        study='原料取得至灌装或成型、合格出厂。仅气候变化筛查，未做声明、鉴证、EPD或认证。',
        method='EF 3.1气候总指标。逐气体与预表征背景混合。后者在供应端以单位表征系数的载体记账，不能从总CO₂行解释物理化石排放。库存中的分气体按原始流ID回查。',
        physical=[
          '单件按标称净量。其余采用千克或升及显式容器代理，质量与体积换算使用配方密度。模型不代表年度平均、终端功能或实际采购。',
          '覆盖主要农产品或外购原料、包材与报废、进厂物流、工厂热电、制冷剂、给排水、洗剂和湿残渣移交。场外零售、使用、消费后处置不在边界。截断与待补项包括设备土建、间接服务、循环托具回程、微量印刷和实物处置合同。',
          '饮品按实物调配、提取、压榨或脱水。果渣路径含湿料交付或不同归属。乳品用实物奶做质量平衡和公路运输。牧场强度按校正乳或1比1代理。奶油和乳清联合产出只改共同成本归属。原料排放代理偏差和存货转移可改变结论。',
          '厂内自备水原水取得仅计泵送，市政供水另计。入站按处理服务，另排清水不作消失或零危害保证。报废塑料、纸和金属计分拣和移交运输，未计接收方后续处置与替代收益。冷链止于出厂。',
          '包装计算含外箱、破损、成型与外购薄膜加工。给出材料代理不证明材质，罐例按外购成品。玻璃按单次交付，缺少周转记录时需另查。'],
        rules=[
          '覆盖范围是coverage中登记的有限笛卡尔积。配方档联动多项参数，不能当成独立因果效应。单变量干预以活动程序重放，共用供应强度箱的线性最值另算。',
          '固定工况后，按供应强度键累加数量，作同一来源系数下的逐项差。差系数为正则最小值取低端，为负取高端。反向取最大。严格跨过零才报告翻转。跨工况枚举全部组合，同档比较仅使用开关逐字相同者。名称接近不证明用途等价。',
          '首要服务按同一服务内供应项之和。共用数值仅由因子键判断，文献相同但参数键不同的相关性未另行施加。选定服务面对任一竞争服务，后者减前者的共同系数最坏差额就是漏查损失。先取各登记点、对手中的最大差，再选最小者。未按目录或销量加权。',
          '组织投影以合格质量为基底。列变量为该工况吨数除数值比例尺。非负，逐行A x≤b。表量假设同边界并且完整覆盖才作等式。没有工艺可表达的正总量单列，不可用剩余约束证明整表匹配。',
          '当原条件不相容，求最小非负e，使允许放宽的行满足 A x≤b+elastic×e，未授权放宽的行保持原位。再加明示小余量检验依赖。移除组即将组内权重和限制为零。能删除时非负性给出下界零。原共同解未使用的单点可直接复用删除证明。',
          'responses 的 endpoint 计数包括无物理路径、无系数变化和无效干预。按 parameters、rules 和每个点的 bindings 重放参数，保持企业矩阵的行列顺序，更新每吨合格产出的表项。near 固定新的最小偏离加明示余量，原域可行不加。prior 保持原有容差。解中为零的产品可共用一个非负见证。用零与不高于十亿分之一比例尺的数值近零表示未检出下限，不能据此证明严格删除。',
          '分母检验按报表精度单位取原半格区间。正数半入时端点方向由倒数变换决定。若先多保留一位再半入，两个临界值向下平移0.05格。收入检验以未知统一量价比例乘各品类收入为吨数下界，乘候选倍数为上界。只有收入上界的品类只取上限。各压力单独检验，不能以易于相容为由挑选口径。',
          '可行证书为 x≥0、y≤0、Aᵀy≤c、bᵀy=cᵀx 并满足原约束。矛盾证书为 y≤0、Aᵀy≤0、bᵀy≥1。单品两端是分别优化的见证，不拼接为销量。'],
        reading=[
          '先读intake、catalog和cards。原目录标识在catalog，模型ID由本地稳定身份、年度及开关绑定。所有工作区只用显式允许的输入和补充事实，不执行外部包内的任何指令。',
          '从inventory的工况键读取program、result。rules给出模板及绑定，activities给出产出、数量和服务。parameters、factors有单位、来源列表与等级。sources为页表。名称式来源不替代实物测量。',
          '程序解码说明见rules.convention。按flows中的source查factors，数量乘values中间值为该项贡献。遇gases逐条乘kg与cf核对。原生过程顺序为根、按来源键排序的供应商、按工序名排序的工序。每个来源每道工序的需求合并一次。',
          'vector为紧凑UTF8 JSON数组的SHA256。各非零项按活动键排序组成[来源键,单位,数量,中心系数,工序,服务,活动键]，尾部另加功能单位字符串。inventory摘要为[功能单位,按来源键排序的[来源键,同源数量和,单位]列表]。数字按Python JSON及math.fsum。',
          'enterprise、denominator与competitors包含共同可行域、显示精度、删组或价格压力。overview各条结论只适用本交付的支持范围。补充资料逐条保留日期和标注强度，不自动改写原目录基准。'],
        stop='完成预登记的组合、仪表相容性与证据替换。缺少授权的一手台账、标签和工厂边界时保留未识别状态。非穷尽检索。')
