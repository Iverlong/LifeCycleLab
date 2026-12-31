"""Batch orchestration. No evaluation imports or external data discovery."""
from collections import Counter
from dataclasses import asdict
from pathlib import Path
import io,csv,json,math,os
from itertools import product
from . import store,workspace,ledger,evidence,tidas,insights,tables,reconcile
from core.contract import require,digest,canonical,tag
from core.challenge import challenge
from core.propagate import interventions
from core.portfolio import replay_block
from core.propagation_lp import propagate as carry
from industries.factory import library
from industries import food,transfer,stress
from core.boundary import sensitivity

def prepare(data,mode):
    w=workspace.load({k:data[k]for k in workspace.FILES})
    lib=library(store.load(store.ROOT/'datasets/background.json'),tidas.METHOD_ID)
    workspace.bind(lib,w)
    ann=evidence.attach(w,lib,json.loads(data['supplement.json'])if 'supplement.json'in data else None)
    book=ledger.supplement(ledger.admitted(w),ann)
    items,profiles,gaps=food.plan({k:v for k,v in w['catalog'].items()if not v['hold']},mode)
    gaps.update({k:v['hold']for k,v in w['catalog'].items()if v['hold']})
    require(set(items)|set(gaps)==set(w['catalog']),'intake coverage')
    return w,lib,ann,book,items,profiles,gaps


def census(w,lib,ann,book,items,profiles,gaps):
    return dict(scope=w['intake'],represented=len(items),unclassified=gaps,
        candidate_technologies=dict(Counter(s['route']for s in profiles.values())),
        types=dict(Counter(s['industry']for s in profiles.values())),
        explicit=sum(v['explicit']for v in profiles.values()),
        supplemental=len(ann['observations']),changes=len(ann['patches']),
        meters=[z['meter']for z in book['measurements']],windows=len(book['windows']),
        conditional_tables=[dict(state=v['status'],meters=[r['meter']for r in v['observations']],windows=len(v['windows']))
                            for v in book['linked']['scopes'].values()],
        conflicts=[dict(product=k,conflicts=v['rejected'])for k,v in profiles.items()if v['rejected']])


def probe(label,root,mode,release,annex=None):
    """Record the first attempt even when input loading fails."""
    locked=store.locked(release)
    p=store.path('attempts',label)
    p.mkdir(parents=True,exist_ok=False)
    state=dict(started=store.now(),software=locked,mode=mode,inputs={},status='started')
    store.save(p/'start.json',state)
    try:
        data={}
        for k in workspace.FILES:
            b=workspace.owned(root,k).read_bytes()
            data[k]=b;state['inputs'][k]=workspace.sha(b)
        if annex:
            b=Path(annex).read_bytes();data['supplement.json']=b
            state['inputs']['supplement.json']=workspace.sha(b)
        args=prepare(data,mode)
        state['census']=census(*args)
        state['status']='partial'if args[-1]else 'accepted'
    except Exception as err:
        state.update(status='rejected',error=type(err).__name__,reason=str(err)[:500])
        raise
    finally:
        state['end']=store.now()
        store.save(p/'outcome.json',state)
    return state


def regenerate(base,settings):
    records={n:(base/'inputs'/n).read_bytes()for n in settings['inputs']}
    require({k:workspace.sha(b)for k,b in records.items()}==settings['inputs'],'wrong snapshot')
    args=prepare(records,settings['adapter'])
    w,lib,ann,book,items,profiles,gaps=args
    require(items,'no supported product in this input')
    B,C=food.run(lib,items,profiles)
    revision=evidence.revise(lib,items,B,ann['patches'])
    cases=[v for k in sorted(B)for v in B[k]]
    require(len({q['case']for q in cases})==len(cases),'repeated scenario')
    return args,B,C,revision,cases


def check_coverage(C,inv):
    actual=set();rejected=set()
    for k,t in C.items():
        require(t['product']==k,'coverage owner')
        active=[];skip=[]
        for i,s in t['subsets'].items():
            expected=set()
            axes=s['axes'];names=[u['key']for u in axes]
            for levels in product(*(u['levels']for u in axes)):
                coords=dict(zip(names,levels))
                c=tag('m',k,coords)
                require(c not in expected and coords['evidence']==i,'repeated cell')
                expected.add(c)
            ids={r['id']for r in s['excluded']}
            require(len(ids)==len(s['excluded']) and all(r['reason'] and tag('m',k,r['point'])==r['id']
                      for r in s['excluded']),'unexplained exclusion')
            require(expected==set(s['cases'])|ids and len(expected)==s['planned']==len(s['cases'])+len(ids),'scenario gap')
            require(s['completed']==len(s['cases']),'count discrepancy')
            center={u['key']:u['reference']for u in axes}
            require(tag('m',k,center)==s['local_reference']in s['cases'],'central scenario lost')
            require(all(inv[c]['product']==k and inv[c]['reference']==(i=='catalog'and c==s['local_reference'])
                        for c in s['cases']),'wrong references')
            active.extend(s['cases']);skip.extend(s['excluded'])
        require(len(active)==t['completed']==len(set(active))and t['excluded']==skip and
                len(active)+len(skip)==t['planned'],'scenario total')
        require(not actual.intersection(active),'scenario overlap')
        actual.update(active);rejected.update(s['id']for s in skip)
    require(actual==set(inv) and not rejected.intersection(actual),'noncovered case')
    return dict(covered=len(actual),excluded=len(rejected))


def values(x):
    return {tidas.METHOD_ID:dict(amount=x,unit='kg CO2 Equivalents',version=tidas.METHOD_VERSION)}


def native(base,cases,journal,chunk=72):
    file=base/'checkpoint.json';dest=base/'delivery'/'models'
    settings=store.h(base/'session.json')
    data=store.load(file)if file.is_file()else dict(input=settings,done={},operations={})
    require(data['input']==settings,'checkpoint belongs to another input')
    done=data['done'];output={};providers={}
    for start in range(0,len(cases),chunk):
        batch=cases[start:start+chunk];todo=[]
        for c in batch:
            k=c['case'];folder=dest/k
            if k in done:
                require(done[k]['case_hash']==digest(c),'stale model')
                require(store.tree(folder)==done[k]['files'],'changed prior output')
            else:todo.append(c)
        if todo:
            ticket={}
            require(len(todo)==len(batch),'torn batch')
            solved=tidas.solve_many(todo,dest,receipt=ticket)
            data['operations'][str(start)]=ticket
            for k,v in solved.items():store.save(dest/k/'values.json',values(v))
        for c in batch:
            k=c['case'];folder=dest/k
            rec=output[k]=reconcile.readback(folder,c,providers=providers)
            require(set(z.name for z in folder.iterdir())==set(store.NATIVE),'unexpected native files')
            numbers=store.load(folder/'calc_lcia.json')['items'][0]
            require(store.load(folder/'values.json')==values(numbers['amount'])and
                math.isclose(numbers['amount'],rec['native'],rel_tol=1.e-10),'copy mismatch')
            if k not in done:done[k]=dict(case_hash=digest(c),files=store.tree(folder))
        ticket=data['operations'][str(start)]
        require(ticket['order']==[x['case']for x in batch],'incorrect batch record')
        ticket['archive']=digest({c['case']:done[c['case']]['files'] for c in batch})
        store.save(file,data)
        last=batch[-1];last_id=last['case']
        residual=max(output[c['case']]['max_residual']for c in batch)
        receipt=dict(process=ticket['invocation'],operation=str(start),begin=ticket['start'],end_utc=ticket['end'],returncode=ticket['returncode'],archive=ticket['archive'],start=start+1,end=start+len(batch),number=len(batch),largest_residual=residual,
                  key=last_id,unit=last['unit'],computed=output[last_id]['native'],expected=last['impact'],
                  ports=output[last_id]['links'],digest=digest([done[z['case']]for z in batch]))
        journal.add('batch-'+str(start),f"批次 {start+1} 至 {start+len(batch)} 逐一复查供需连接、矩阵和气候指标。末项 {last_id} 天工返回 {receipt['computed']:.9g} kg CO₂e/{last['unit']}。批内最大差 {residual:.3g}。",
                 call='本地天工求解，解析端口并重组矩阵与服务贡献',observed=receipt,action='solve',tool='node',
                 targets=['docs/execution.json','models/'+last_id+'/prepared.json','models/'+last_id+'/result.json'])
    require(set(done)==set(output)==set(v.name for v in dest.iterdir()),'unmapped native material')
    return output,data['operations']


def check_operations(operations,cases,checkpoint,software):
    import hashlib
    seen=[]
    script=store.ROOT/'runtime/native_batch.mjs'
    for k in sorted(operations,key=int):
        t=operations[k];ids=t['order']
        require(t['driver_sha256']==store.h(script)and t['returncode']==0,'native execution failed')
        require(int(k)==len(seen)and t['count']==len(ids)>0 and set(t['request_sha256'])==set(ids),'operation gap')
        require(t['invocation']==['node','native_batch.mjs','<cli-adapters>','<input-folder>',str(len(ids))] and
                t['backend']=='local/TianGong' and t['start']<=t['end'],'bad command or timestamps')
        for i in ids:
            c=cases[len(seen)]
            require(c['case']==i and digest(c)==checkpoint['done'][i]['case_hash'],'changed operation order')
            require(hashlib.sha256(tidas.request_bytes(c)).hexdigest()==t['request_sha256'][i],'native request changed')
            seen.append(i)
        require(t['archive']==digest({i:checkpoint['done'][i]['files']for i in ids}),'operation archive changed')
    require(len(seen)==len(cases) and checkpoint['operations']==operations,'operation coverage')
    return dict(count=len(operations),requests=len(seen),driver=store.h(script),cli=software['runtime']['cli'])


def analyses(base,settings,cases,lib,B,items,profiles,book,log):
    # Intermediate files are not a second input. Bind each to all cases, the release and the real session.
    key=digest([settings,cases])
    def phase(label,compute):
        f=base/'work'/(label+'.json')
        index=f.with_suffix('.receipt')
        if index.exists():
            record=store.load(index)
            require(record['key']==key and store.h(f)==record['digest'],'stale scientific cache')
            return store.load(f)
        result=compute()
        store.save(f,result)
        store.save(index,dict(key=key,digest=store.h(f)))
        return store.load(f)
    outside=phase('outside',lambda:food.outside(lib,B,profiles))
    controls=phase('analogues',lambda:transfer.compare(lib,B,store.load(store.ROOT/'datasets/controls.json')))
    metrics=controls['coverage']
    log.add('analogues',f"共 {len(metrics['examined'])} 组工程对照有可比工艺。未能联合解释 {len(metrics['failures'])} 组，其中 {len(metrics['joint_only'])} 组逐项可达。共用项目和重复稿不视作独立样本。该试验不改写基准模型。",
        call='枚举各物量表的最小不兼容组合及删项后的最小共同偏离',observed=metrics,
        targets=['docs/analogues.json','docs/sources.json'])
    ch=phase('counterexamples',lambda:challenge(items,B,lib))
    linked=[k for k,v in ch['pairs'].items()if v['common_factors']['reversible']]
    log.add('comparison',f"先按工艺与可比功能量筛选，再保留共享供应假设。{len(ch['pairs'])} 对中有 {len(linked)} 对在基准点仅变供应强度即可逆序。未把分属两款的供应商当作必然不同。",
        call='计算共同供应向量下的成对极值及首项最坏损失',
        observed=dict(pairs=len(ch['pairs']),common_flips=len(linked),examples=linked[:3]),
        targets=['docs/counterexamples.json'])
    def propagate():
        out=interventions(lib,cases)
        del out['graph']['programs']
        out['graph']['see']='程序依赖按 rules.dependencies 存放，经 bindings 展开。'
        return out
    prop=phase('intervention',propagate)
    log.add('intervention',f"单独改变每个有宽度且被引用的参数或排放强度，同一变量在所有引用处同步改变。完成 {prop['calls']} 个重算。无效响应保持可查，不用于推荐。",
       call='重放活动依赖与供应变化，收集受影响产品、实物表和最大响应',
       observed=dict(calls=prop['calls'],experiments=len(prop['experiments']),products=len(prop['ranking'])),
       targets=['docs/intervention.json','docs/rules.json'])
    log.add('joint-purpose','先用符合量纲且在同年度的实物表联合限制非负产量。缺表或无法解释的正总量单列。相容性失败时只在明确标注的偏离范围内分析依赖。不会把单款极值相加或给产品分配销量。')
    org=phase('enterprise',lambda:ledger.analyze(items,B,lib,book))
    for k,v in org.get('blocks',{}).items():
        if 'proof'not in v:continue
        p=v['proof']
        original=p['exact']['repair']['value']
        log.add('joint-'+k,f"{k} 包含 {v['cases']} 个工况。可表示子集的最小共同偏离为 {original:.7%}。逐项检查后又重求了 {len(p['groups'])} 个删除组。未进约束的表有 {len(v['suspended'])} 项。",
            call='对联合系统做原域、最小松弛、单点删除、组删除和承载区间检查',
            observed=dict(scope=k,models=v['cases'],omitted=v['suspended'],groups=len(p['groups']),
                     error=original,singletons=p['singleton']['checked'],verification=p['exact_check']),
            targets=['docs/enterprise.json'])
    if not org.get('blocks'):
        log.add('blocked-ledger','组织投影保留为未识别。'+org['reason'],call='审阅总表分母和可比性',
                observed=org,targets=['docs/enterprise.json'])
    other=phase('competitors',lambda:ledger.competitors(items,B,lib,book,org))
    flags={k:dict(sales=v['sales']['status'],joint=v.get('additional',{}).get('proof',{}).get('value'))for k,v in other.items()}
    log.add('alternatives','额外观测与收入约束仅作为竞争解释。缺少销售额、分类不齐或同边界分母缺失时，保留缺口。未反向修改配方、产量或分摊比例。',
       call='只对可核实字段追加约束，比较前后所需容差与价格压力',observed=flags,targets=['docs/competitors.json'])
    shifts=phase('responses',lambda:carry(lib,cases,prop,org))
    events={k:dict(coverage=t['coverage'],strict_matches=len(t['effect']['exact']),
            changed_floors=len(t['effect']['members']))for k,t in shifts['scopes'].items()}
    log.add('recourse','逐个改变共享变量，重算全部受影响的工况、单位产出量和企业矩阵。在新最小偏离附近与旧容差内分别核查每行最低产量。没有同边界企业观测时不推演企业产量。',
              call='按参数与作用范围重建联合约束，检查最小承载量是否改变',observed=events,
              targets=['docs/responses.json','docs/enterprise.json'])
    limits=phase('boundaries',lambda:sensitivity(org))
    exposure={k:{level:dict(nontrivial=len(z['order']),admit=sum(bool(v)for v in z['order'].values()),checks=z['checks'])
                for level,z in x['domains'].items()}for k,x in limits['layers'].items()}
    log.add('submeters','对原可表示域中删除会导致冲突的非平凡组，再逐一检查每张表的单向偏移。区分固定其余原表和保留原容差的两种实验。数值不证明实际移交。',
           call='核查逐表边界修正的最小值与原始对照',observed=exposure,targets=['docs/boundaries.json'])
    free=phase('stress',lambda:stress.stress(lib,cases,controls,org))
    summary={k:dict(original=v['initial'],expanded=v['expanded'],sufficient=v['minimal_releases'])for k,v in free['organization'].items()}
    log.add('decoupling',f"分别解除清洗、设备与过程损失对配方档的绑定。{free['grid']['expected']} 次物量试验有 {free['grid']['valid']} 次在域内。复核各个释放子集并保存可行见证。没有向原生交付增加新基准模型。",
          call='按全部组合重放物量，并重解原先的项目和企业条件',observed=dict(scopes=summary,
                  valid=free['grid']['valid'],stream=free['grid']['stream_sha256']),targets=['docs/stress.json','docs/rules.json'])
    return outside,ch,prop,org,other,shifts,controls,limits,free


def manifest(label,w,items,cases,documents,claims):
    header=w['intake']
    products=[dict(id=k,name=v.title,year=int(header['year']),unit=v.unit)for k,v in items.items()]
    models=[]
    for c in cases:
        base=c['reference']
        models.append(dict(case=c['case'],product=c['product'],directory='models/'+c['case'],stage='cradle-to-gate',
                  role='baseline'if base else 'sensitivity',scenario='baseline'if base else tag('s',c['point'])))
    return dict(company=header['entity'],version=label,title='企业目录的原料至出厂气候筛查',
        boundary='cradle-to-gate',products=products,models=models,indicators=[tidas.METHOD_ID],
        documents={k:'docs/'+k+'.json'for k in documents},
        declared_claims=[dict(id=k,claim_text=v,source_ref='overview#/statements/'+k)for k,v in claims.items()])


def csv_table(file,header,rows):
    f=io.StringIO(newline='');writer=csv.writer(f);writer.writerow(header)
    def safe(v):
        if isinstance(v,str)and v.lstrip().startswith(('=','+','-','@')):return "'"+v
        return v
    writer.writerows([[safe(v) for v in row]for row in rows])
    store.write_bytes(file,f.getvalue().encode('utf-8-sig'))


def exports(base,w,cards,report,org,cases):
    dest=base/'results';store.save(dest/'summary.json',report['summary'])
    r=[];asks=[];keys={k:t['code']for k,t in w['catalog'].items()}
    for k,row in sorted(w['catalog'].items(),key=lambda a:a[1]['line']):
        card=cards[k]
        low,high=card.get('point_range',[None,None])
        r.append([row['line'],keys[k],k,row['name'],row['group'],row['annual'],card['status'],card.get('unit'),
                 card.get('score'),low,high,card.get('intensity'),card.get('basis'),card.get('stable'),
                 ' / '.join(card.get('flags',[])),card.get('reason')])
        for i,ask in enumerate(card['requested'],1):asks.append([keys[k],row['name'],i,ask])
    csv_table(dest/'products.csv',['原行','原号','键','名称','原分组','当年有据','状态','功能单位','基准 kg CO₂e','工况低值','工况高值',
                '折算强度 kg CO₂e','强度分母','首项严格稳定','限制','未完成原因'],r)
    csv_table(dest/'requests.csv',['原号','名称','序号','补证建议'],asks)
    csv_table(dest/'scenarios.csv',['原号','工况','基准','功能单位','kg CO₂e','折算单位','折算强度','技术','条件','清单摘要'],
      ([keys[t['product']],t['case'],t['reference'],t['unit'],t['impact'],t['equivalent_unit'],t['intensity'],
       t['technology']['route'],canonical(t['point']).decode(),t['inventory']]for t in cases))
    ranks=[]
    for k,v in org.get('blocks',{}).items():
        if 'proof'not in v:continue
        p=v['proof'];d=p['corridor']or p['exact']
        for group in d['ranking']:
            stat=d['scores'][group];tags=p['descriptions'][group]
            ranks.append([k,p['conclusion'],p['radius'],group,keys.get(tags.get('product')),
                canonical(tags).decode(),len(p['groups'][group]),len(p['groups'][group])==v['cases'],
                stat['needed'],stat['min_fraction']*p['shape']['scale'],stat['incremental_error']])
    csv_table(dest/'ablation.csv',['范围','解释域','最大相对偏离','组','原号','筛选条件','列数','全体列','不可全删','条件下限 t','删组增量'],ranks)


def run(label,root,mode,release,annex=None):
    base,settings=store.capture(label,root,mode,release,annex)
    dest=base/'delivery'
    j=store.Journal(base)
    j.add('mandate','委托摘要，按企业整体目录做生命周期建模，复用相同程序，追查共用假设、反例与需补充的证据。此处从本次运行开始记录自动决定与结果，未收录开发期全部对话。没有把研究者的代理值当作用户确认的事实。')
    j.add('bound','只读取指定三份文件以及明确指定的补件。排除缺权限、超期、受保护或无定位的引用。产品名称、标签、容器和工程代理分开判断。不读取其他方法的结果。',
          call='固定输入字节和计算环境',observed=dict(inputs=settings['inputs'],runtime=settings['software']['runtime']))
    args,B,C,revision,cases=regenerate(base,settings)
    w,lib,ann,book,items,specs,gaps=args
    n=census(*args)
    j.add('mapping',f"登记 {w['intake']['rows']} 行，{len(items)} 行建立工艺，{len(gaps)} 行未识别。只有 {n['explicit']} 行显式净量作为单件。保留家族或品类代理。补件分条件计算，不拼接不同批次、不覆盖原目录。",
          call='筛选证据权限、期间和工艺路径',observed=dict(rows=len(w['catalog']),explicit=n['explicit'],types=n['types'],
             examples=list(gaps)[:6],blocked=len(w['intake']['screened_out']),observations=n['supplemental'],
             tables=n['meters'],inputs_with_range=n['windows']),targets=['docs/intake.json','docs/profiles.json','docs/denominator.json'])
    j.add('engineering','工厂实测与采购数据有限。按原料到厂门模型，原料、热电、供排水、运输、包装及辅助项分开核算。基准使用登记中档和指定技术路径。配方、包装与工艺按预设有限轴变化。区间是压力试验，未指定分布。')
    rules=tables.pack_rules(lib)
    inv,activity=tables.compress_cases(cases,lib,rules)
    checked=tables.replay_rows(rules,inv,activity,lib.parameters,lib.factors)
    coverage=check_coverage(C,inv)
    j.add('inventory',f"已重放 {len(inv)} 个工况，独立的活动结果有 {len(activity)} 份，期内有 {len(revision['interventions'])} 项有来源的数值修订。全部组合已计数。非中心方案不代表额外出售的产品。",
        call='构建物料平衡，重放活动程序、服务贡献和组合覆盖',
        observed=dict(replay=checked,coverage=coverage,changed=len(revision['changed']),controls=revision['controls']),
        targets=['docs/coverage.json','docs/revision.json','docs/activities.json'])
    trace,operations=native(base,cases,j)
    receipt=check_operations(operations,cases,store.load(base/'checkpoint.json'),settings['software'])
    execution=dict(record=receipt,calls=operations,
        limits='批次输入按生成时字节复现。命令只保留可迁移的相对描述。起止时间和成功退出为本地记录，不表示第三方认证或上游数据实测。')
    outside,ch,prop,org,other,shifts,controls,limits,free=analyses(base,settings,cases,lib,B,items,specs,book,j)
    s=insights.summarize(w,items,specs,gaps,B,C,outside,prop,ch,org,trace)
    crd=insights.cards(w,items,specs,gaps,B,C,lib,prop,ch,org,outside,shifts,controls,limits,free)
    report=insights.overview(s,w,org,ch,prop,book,items,other,settings['software']['lock'],shifts,controls,limits,free)
    docs=dict(overview=report,intake=w['intake'],catalog=w['catalog'],profiles=specs,items={k:asdict(v)for k,v in items.items()},
          annex=ann,revision=revision,inventory=inv,activities=activity,rules=rules,coverage=C,sources=lib.sources,
          parameters=lib.parameters,factors=lib.factors,outside=outside,counterexamples=ch,intervention=prop,
          denominator=book,enterprise=org,competitors=other,cards=crd,ports=trace,responses=shifts,analogues=controls,execution=execution,
          boundaries=limits,stress=free)
    m=manifest(label,w,items,cases,docs,report['statements'])
    for key,value in docs.items():store.save(dest/m['documents'][key],value)
    store.save(dest/'manifest.json',m)
    exports(base,w,crd,report,org,cases)
    j.add('limits',f"已列出每行的证据强度、条件与补件。可严格保持首要服务的行有 {s['stable']} 个。{s['vectors']} 种基准清单不足以辨认所有品牌或原料。继续校准须补合同、工单、标签与同口径总表。不报告企业总足迹。",call='导出逐产品核查清单和模型索引',
          observed=dict(rows=len(crd),requests=sum(len(t['requested'])for t in crd.values()),coverage=coverage,max_error=s['max_error']),
          targets=['docs/cards.json','docs/overview.json','manifest.json'])
    j.publish(dest/'history'/'events.jsonl')
    require(store.tree(base/'inputs')==settings['inputs']and store.locked(release)==settings['software'],'modified inputs')
    require(not (base/'seal.json').exists(),'run already sealed')
    f=dict(label=label,session=store.h(base/'session.json'),software=settings['software'],at=store.now(),
           inputs=settings['inputs'],delivery=store.tree(dest),results=store.tree(base/'results'),
           journal=store.h(base/'journal.json'),checkpoint=store.h(base/'checkpoint.json'))
    checkpoint=store.load(base/'checkpoint.json')
    require(set(f['delivery'])==set(m['documents'].values())|{'history/events.jsonl','manifest.json'}|
            {'models/'+k+'/'+n for k in inv for n in store.NATIVE},'unexpected delivery file')
    for key,entry in checkpoint['done'].items():
        require(all(f['delivery']['models/'+key+'/'+n]==v for n,v in entry['files'].items()),'native file modified')
    store.save(base/'seal.json',f)
    store.verify(label)
    return s

def deep_check(label):
    f=store.verify(label)
    base=store.path('runs',label)
    opts=store.load(base/'session.json')
    store.locked(opts['software']['label'])
    args,B,C,revision,cases=regenerate(base,opts)
    w,lib,ann,book,items,profiles,gaps=args
    dest=base/'delivery';m=store.load(dest/'manifest.json')
    def doc(k):return store.load(dest/m['documents'][k])
    expected=dict(catalog=w['catalog'],intake=w['intake'],profiles=profiles,parameters=lib.parameters,
                 annex=ann,sources=lib.sources,factors=lib.factors,denominator=book,revision=revision,coverage=C,
                 items={k:asdict(i)for k,i in items.items()})
    for k,v in expected.items():require(digest(v)==digest(doc(k)),'cannot regenerate '+k)
    rules=tables.pack_rules(lib)
    inv,act=tables.compress_cases(cases,lib,rules)
    for k,v in [('rules',rules),('inventory',inv),('activities',act)]:require(digest(doc(k))==digest(v),'table mismatch '+k)
    num=tables.replay_rows(*(doc(k) for k in ('rules','inventory','activities','parameters','factors')))
    status=check_coverage(doc('coverage'),inv)
    receipt=doc('execution');checkpoint=store.load(base/'checkpoint.json')
    require(check_operations(receipt['calls'],cases,checkpoint,opts['software'])==receipt['record'],'execution mismatch')
    require(all(f['delivery']['models/'+i+'/'+name]==h for i,v in checkpoint['done'].items() for name,h in v['files'].items()),
            'bound native result changed')
    ports=doc('ports');providers={};traces={}
    for c in cases:
        k=c['case'];rec=traces[k]=reconcile.readback(dest/'models'/k,c,providers=providers)
        require(rec==ports[k],'port verification')
        actual=store.load(dest/'models'/k/'calc_lcia.json')['items'][0]
        require(store.load(dest/'models'/k/'values.json')==values(actual['amount']),'inconsistent native totals')
    require(set(traces)==set(ports)==set(inv),'missing ports')
    ch=challenge(items,B,lib);outside=food.outside(lib,B,profiles)
    require(digest(outside)==digest(doc('outside'))and digest(ch)==digest(doc('counterexamples')),'comparisons changed')
    controls=transfer.compare(lib,B,store.load(store.ROOT/'datasets/controls.json'),doc('analogues'))
    org=doc('enterprise');checks={}
    for key,info in org.get('blocks',{}).items():
        if 'proof'in info:
            checks[key]=replay_block(info['proof'])
            require(digest(checks[key])==digest(info['verified']),'invalid region '+key)
    test=ledger.competitors(items,B,lib,book,org)
    require(digest(test)==digest(doc('competitors')),'competing explanation mismatch')
    prop=interventions(lib,cases)
    del prop['graph']['programs']
    original=doc('intervention');original['graph'].pop('see')
    require(digest(prop)==digest(original),'recalculation failed')
    s=insights.summarize(w,items,profiles,gaps,B,C,outside,prop,ch,org,traces)
    shifts=carry(lib,cases,prop,org,expected=doc('responses'))
    require(digest(shifts)==digest(doc('responses')),'unreproducible group response')
    limits=sensitivity(org,doc('boundaries'))
    free=stress.stress(lib,cases,controls,org,expected=doc('stress'))
    crd=insights.cards(w,items,profiles,gaps,B,C,lib,prop,ch,org,outside,shifts,controls,limits,free)
    require(digest(crd)==digest(doc('cards')),'product card mismatch')
    overview=insights.overview(s,w,org,ch,prop,book,items,test,opts['software']['lock'],shifts,controls,limits,free)
    require(digest(overview)==digest(doc('overview')),'summary mismatch')
    require(m==manifest(label,w,items,cases,m['documents'],overview['statements']),'incorrect manifest')
    return dict(seal=store.h(base/'seal.json'),files=len(f['delivery']),tables=num,grid=status,interventions=prop['calls'],
         pairs=len(ch['pairs']),native=len(traces),largest=s['max_error'],cases=checks)
