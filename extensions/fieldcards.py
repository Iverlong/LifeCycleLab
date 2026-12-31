"""Derive field notes from frozen books and supplemental numeric certificates.

No evaluation reports, target grades, company rules or web access. The code
keeps the scope of each numerical claim attached when a card is separated.
"""
from pathlib import Path
from collections import defaultdict,Counter
import csv,gzip,hashlib,io,json,math,os,re,sys,tempfile,zipfile

def need(ok,why):
    if not ok:raise ValueError(str(why))
def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(x):return json.dumps(x,sort_keys=True,allow_nan=False,ensure_ascii=False,separators=(',',':')).encode()
def read(f):return json.loads(f.read_bytes())
def equal(x,y,label):need(math.isclose(x,y,abs_tol=2.e-10,rel_tol=2.e-10),label)
def fmt(x):return format(x,',.8g')
def clean(text):
    s=str(text).replace('\r',' ').replace('\n',' ').replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')
    return re.sub(r'([\\\[\]|`*_])',r'\\\1',s)
def safe(text):
    return "'"+text if isinstance(text,str) and text.lstrip().startswith(('=','@','-','+')) else text
def csv_bytes(rows):
    out=io.StringIO(newline='')
    width=len(rows[0]);w=csv.writer(out)
    for r in rows:
        need(len(r)==width,'csv fields')
        w.writerow([safe(c)for c in r])
    return out.getvalue().encode('utf-8-sig')
def put(path,data):
    if path.exists():need(path.read_bytes()==data,'different output '+str(path))
    else:
        with path.open('xb')as f:f.write(data)

def format_scope(pid,scope,attrs):
    attrs=dict(attrs);owner=attrs.pop('product',None)
    need(owner in (None,pid),'wrong row intersection')
    need((owner is None)==(scope=='shared'),'wrong population')
    parts=' 且 '.join(k+'='+str(v)for k,v in sorted(attrs.items()))
    if owner is None:return '本层全部符合条件的工况组 · '+parts
    return '本行与工况的交集 · '+parts if parts else '仅本行全部工况'

def physical_sections(pid,card,blocks):
    result=[]
    for label,z in sorted(card['enterprise'].items()):
        b=blocks[label];proof=b['proof'];scale=proof['shape']['scale']
        need(pid in proof['exposure'],'not in scope')
        equal(z['tolerance'],proof['radius'],'corridor')
        records=(proof.get('corridor')or proof['exact'])['scores']
        positions=[]
        for kind in ('own','shared'):
            for group in z[kind]:
                ref=group['group'];attr=group['attributes']
                need(proof['descriptions'][ref]==attr,'unbound deletion')
                equal(group['conditional_minimum'],records[ref]['min_fraction']*scale,'lower bound')
                positions.append(dict(name=format_scope(pid,kind,attr),type=kind,group=ref,
                    lower=group['conditional_minimum'],increment=group['more_relative_room']))
        result.append(dict(scope=label,unit=proof['shape']['unit'],groups=positions,
            radius=z['tolerance'],lower=z['min'],upper=z['max'],suspended=z['excluded_meters']))
    return result

def assess_pressure(d):
    full=d['records'][d['full']];best=d['records'][d['best_fixed']]
    if d['unresolved']:condition='数值待核'
    elif full['state']!='compatible':condition='允许混用仍无解'
    elif not d['fixed_possible']:condition='须允许混用'
    elif d['fixed_possible']<d['fixed_count']:condition='仅部分统一组合有解'
    else:condition='各统一组合都有解'
    return dict(title=d['metadata']['title'],condition=condition,mixed=full['minimum'],
        fixed=best['minimum'],count=d['fixed_count'],possible=d['fixed_possible'],
        required=[k for k,v in d['axes'].items()if not v['feasible']] if full['state']=='compatible' else [])

def bound(input_dir,linked_file,regime_file):
    raw=(input_dir/'seal.json').read_bytes();z=json.loads(raw);digest=sha(raw)
    def load(k):
        f='docs/'+k+'.json';buf=(input_dir/'delivery'/f).read_bytes()
        need(sha(buf)==z['delivery'][f],'stale data '+k)
        return json.loads(buf)
    l=linked_file.read_bytes();t=regime_file.read_bytes()
    dec=json.loads(gzip.decompress(l));reg=json.loads(gzip.decompress(t))
    need(reg['seal']==dec['seal']==digest,'incompatible analysis')
    here=Path(__file__).resolve()
    need(dec['program']==sha(here.with_name('linked_effects.py').read_bytes()) and
         reg['engine']==sha(here.with_name('regimes.py').read_bytes()) and
         reg['adapter']==sha(here.with_name('food_regimes.py').read_bytes()),'unrecognized extensions')
    books={k:load(k)for k in ['intake','catalog','cards','inventory','counterexamples','enterprise','intervention',
                            'analogues','parameters','factors']}
    meta=dict(schema='field-notes/1',seal=digest,lock=z['software']['lock'],label=z['label'],
        script=sha(here.read_bytes()),linked=sha(l),regimes=sha(t),heading=books['intake']['heading'],
        year=books['intake']['year'],enterprise_status=reg['organization'])
    return meta,books,dec,reg

def pair_contacts(answers):
    affected=defaultdict(lambda:defaultdict(Counter));control=defaultdict(Counter)
    for k,g in answers.items():
        for domain,z in g['domains'].items():
            if z is None:continue
            for p in (g['left'],g['right']):
                if z['status'][0]=='both':control[p][domain]+=1
                for a in z['change']:affected[p][int(a)][domain]+=1
    return affected,control

def floor_moves(systems):
    hits=defaultdict(lambda:defaultdict(list))
    for label,d in systems.items():
        initial=d['control']['positive'];eps=d['scale']*1.e-9
        for a in d['responses']:
            if a['status']!='solved':continue
            s=d['proofs'][a['proof']]
            for p in sorted(set(initial)|set(s['near'])|set(s['prior']or{})):
                prior=s['prior'].get(p,0.)if s['prior']is not None else None
                new=s['near'].get(p,0.);old=initial.get(p,0.)
                if (prior is None or abs(old-prior)<eps)and abs(old-new)<eps:continue
                hits[p][a['index']].append(dict(scope=label,unit=d['unit'],initial=old,same=prior,
                       near=new,old_tol=d['control']['radius'],new_tol=s['radius']))
    return hits

def units_and_regret(c,r,a):
    # The optimization compares normalized services. The report may show a
    # single item; its service contrast has to be multiplied by the amount.
    base=c['adverse'];b=r['equivalent']
    equal(base['alternative']-base['chosen'],base['gap'],'leader contrast')
    need(a['gap']<=base['gap']+1.e-12,'not a minimax choice')
    need(b>0 and c['unit']==r['unit']and c['basis']==r['equivalent_unit'],'output unit')
    equal(c['intensity']*b,c['score'],'normalization')
    equal(a['alternative']-a['chosen'],a['gap'],'contrast')
    need(a['gap']>=-1.e-12,'negative regret')
    return dict(quantity=b,basis=c['basis'],unit=c['unit'],priority=c['priority'],chief=c['leader'],
          base_gap=base['gap'],base_reported_gap=base['gap']*b,base_witness=base,
          gap=a['gap'],reported_gap=a['gap']*b,other=a['other'],case=a['case'],
          selected=a['chosen'],rival=a['alternative'],point=a['values'],control=c['reference'],
          reported=c['score'],normalized=c['intensity'],stable=c['stable'],limits=c['point_range'])

def movement(row,a,arms,books,pairs,lower,member):
    z=arms[a];f=books['factors']if z['role']=='factor'else books['parameters']
    src=f[z['key']];name=z['id'];b=row['services']
    old,new=[b[row['recommendations'][i]]for i in (0,a)]
    leader,after=[b[row['leaders'][i]]for i in (0,a)]
    meaning='kg CO₂e/'+z['unit']if z['role']=='factor'else z['unit']
    addresses=books['intervention']['experiments'][name]['members']
    return dict(index=a,key=name,level=z['side'],label=z['label'],value=z['value'],unit=meaning,
         prompt=z['prompt'],sources=z['sources'],definition=src['meaning'],direct=member in addresses,
         readers=len(addresses),priority=[old,new],leader=[leader,after],stable=[row['stable'][i]for i in (0,a)],
         comparisons=dict(pairs.get(a,{})),floors=lower.get(a,[]))

def build(meta,b,dec,reg):
    cards=b['cards'];cat=b['catalog'];cases=b['inventory'];arms=dec['interventions']
    need(cards.keys()==cat.keys() and set(dec['products'])=={p for p,c in cards.items()if c['status']!='unresolved'},'catalog')
    changes,control=pair_contacts(dec['pairs'])
    floors=floor_moves(dec['enterprise']['systems'])
    systems={k:assess_pressure(z)for k,z in reg['systems'].get('organization',{}).items()}
    refs={k:assess_pressure(z)for k,z in reg['systems'].get('reference',{}).items()}
    data={};observed=set();stats=Counter();grid=b['enterprise'].get('blocks',{})
    for pid,x in sorted(cat.items(),key=lambda t:t[1]['line']):
        c=cards[pid]
        need(x['line']not in observed and c['id']==pid,'duplicate line')
        observed.add(x['line']);stats['rows']+=1
        d=data[pid]=dict(line=x['line'],name=c['label'],status=c['status'],level=x['level'],
                         year_basis=x['year_basis'],annual=x['annual'],group_only=x['annual_group_only'])
        if c['status']=='unresolved':
            d['reason']=c['reason'];stats['held']+=1;continue
        row=dec['products'][pid];g=b['counterexamples']['products'][pid];v=c['technical']
        base=cases[c['reference']]
        need(c['reference']==row['reference'] and base['reference']and base['product']==pid,'wrong reference')
        need(c['priority']==g['minimax'] and c['leader']==g['reference'] and
          c['adverse']==g['choices'][c['leader']] and all(cases[g['choices'][s]['case']]['product']==pid for s in (c['leader'],c['priority'])),'wrong decision')
        score=units_and_regret(c,base,g['choices'][c['priority']])
        equal(row['regret'][0],score['gap'],'regret replay')
        stats['modeled']+=1;stats['per_item']+=int(score['unit']!=score['basis'])
        stats['different_priorities']+=int(score['chief']!=score['priority'])
        stats['normalized_candidates']+=len(c['vectors'])>1
        layers=physical_sections(pid,c,grid)
        for part in layers:
            need(part['scope']in systems,'missing physical regime')
            part['regime']=systems[part['scope']]
            for item in part['groups']:stats[item['type']]+=1
        tests=set(map(int,row['change']))|set(changes[pid])|set(floors[pid])
        moves=[movement(row,i,arms,b,changes[pid],floors[pid],pid)for i in tests]
        moves.sort(key=lambda w:(w['priority'][0]==w['priority'][1],
             not any(f['same']is not None and abs(f['same']-f['initial'])>1.e-8 for f in w['floors']),
             w['leader'][0]==w['leader'][1],-w['comparisons'].get('common_factors',0),w['index']))
        stats['changes']+=len(moves)
        stats['indirect']+=sum(not m['direct'] for m in moves)
        stats['action_change']+=int(any(m['priority'][0]!=m['priority'][1] for m in moves))
        refs_for={k:refs[k] for k in c.get('analogues',[])if k in refs}
        need(all(pid in reg['systems']['reference'][k]['metadata']['members']for k in refs_for),'reference scope')
        d.update(score=score,flags=c['flags'],models=c['cases'],copies=len(c['vectors']),label=x['code'],
                 pack=v['pack_source'],size=v['size_source'],explicit=v['explicit'],route=v['route'],
                 same_unit_pairs=len(c['pairs']),reversals=dict(control[pid]),tests=moves,systems=layers,
                 external=refs_for,sources=c['sources_used'])
    return dict(meta=meta,stats=dict(stats),rows=data)

def table(*cells):return '| '+' | '.join(map(clean,cells))+' |'
def regime_line(block):
    return (block['condition']+'。允许三轴混用时最小偏差 '+format(block['mixed'],'.5%')+
           '，三轴同时统一时最小偏差 '+format(block['fixed'],'.5%')+'。')
def article(meta,p,d,brief=False):
    doc=['# '+clean(d['name'])+' · 第 '+str(d['line'])+' 行','',
     f"{clean(meta['heading'])}　{clean(meta['year'])}　|　{clean(d['level'])}　|　{clean(d['year_basis'])}",'',
     '仅供补证和检查原料至出厂的气候假设。不能作为正式产品声明、采购排名或集团年度总量。引用本页时请同时说明目录层级和适用时期。','']
    if d['status']=='unresolved':
        doc+=['## 暂不计算','',clean(d['reason']),'','只登记可独立核实的产品资料、许可、日期、实际规格和工艺。缺失量留空。']
    else:
        z=d['score'];unit=z['unit'];basis=z['basis'];ca='kg CO₂e / '+unit;cb='kg CO₂e / '+basis
        doc+=['## 先核对身份和功能量','',
            f"原目录编码 {clean(d['label'])}，工艺键 {clean(d['route'])}。净量依据为 {clean(d['size'])}，包装依据为 {clean(d['pack'])}。先取带日期、批号和净量的标签及同批工单，核对生产主体。",'',
            '本次工作区有单品年度依据，仍须确认当期实际产量。'if d['annual'] else
                '本次工作区缺少单品年度依据。禁止直接作为该年实绩。','',
            table('计算量','参考计量','按交付单位'), '|---|---:|---:|',
            table('基准估算',fmt(z['normalized'])+' '+cb,fmt(z['reported'])+' '+ca),
            table('只查首项 '+z['chief']+' 的最坏差距',fmt(z['base_gap'])+' '+cb,fmt(z['base_reported_gap'])+' '+ca),
            table('先查 '+z['priority']+' 的最坏差距',fmt(z['gap'])+' '+cb,fmt(z['reported_gap'])+' '+ca),'',
            f"每 {clean(unit)} 对应 {fmt(z['quantity'])} {clean(basis)}。本行 {d['models']} 个工况在基准背景因子下为 {fmt(z['limits'][0])} 至 {fmt(z['limits'][1])} {clean(ca)}。这是登记范围，不表示统计置信度。",'',
            '## 取证顺序','',
            f"基准首项为 **{clean(z['chief'])}**。考虑其他工况和共用背景因子后，优先核实 **{clean(z['priority'])}**。这一选择让可能漏掉的最大贡献差距尽量小，不代表最大可减排量。",'',
            f"优先项最不利工况 {clean(z['case'])} 中，所选环节为 {fmt(z['selected'])} {clean(cb)}，对照环节 {clean(z['other'])} 为 {fmt(z['rival'])} {clean(cb)}。绝对差不表示整件实测差。",'',
            f"包括本行在内共有 {d['copies']} 行采用同一个基准采购向量。登记的同单位比较有 {d['same_unit_pairs']} 对，其中固定工况下可找到相反顺序的有 {d['reversals'].get('common_factors',0)} 对。重复向量不能当作多次独立测量。",'']
        if d['flags']:doc+=['- '+clean(w) for w in d['flags']]+['']
        doc+=['### 改变补查项、首项或企业下限的输入','']
        focus=[v for v in d['tests'] if v['priority'][0]!=v['priority'][1]or v['floors']or v['leader'][0]!=v['leader'][1]]
        if brief:
            doc+=[f"简版按是否改变优先项、原容差下限和首项排序，以下显示前 {min(3,len(focus))} 条。参数影响、完整组下限与试验条件见[逐项证据](../details/{int(d['line']):06d}.md)。",'']
            focus=focus[:3]
        if not focus:doc+=['未发现这一类变化。其他同时变动未全部检验。','']
        for m in focus:
            change=['补查 '+m['priority'][0]+' → '+m['priority'][1]] if m['priority'][0]!=m['priority'][1] else []
            if m['leader'][0]!=m['leader'][1]:change.append('基准首项 '+m['leader'][0]+' → '+m['leader'][1])
            if m['floors']:change.append('影响企业约束中的本行下限')
            place='本行直接使用'if m['direct']else'由其他产品传导'
            doc+=[f"- 试验 {m['index']}，{clean(m['label'])} 固定为 {fmt(m['value'])} {clean(m['unit'])}，{place}。"+clean('，'.join(change))+'。'+
                  clean(m.get('prompt')or'核实来源日期、适用工厂、工艺和单位。')+' '+clean(m['key'])]
            for hit in m['floors']:
                prev='无解'if hit['same']is None else fmt(hit['same'])
                doc+=[f"  - {clean(hit['scope'])} 层，原容差 {hit['old_tol']:.6%} 的下限从 {fmt(hit['initial'])} 变为 {prev}。新容差 {hit['new_tol']:.6%} 下为 {fmt(hit['near'])}。物量单位 {clean(hit['unit'])}。"]
        if focus:doc+=['']
        doc+=['## 企业实物账','',
          '下限均是原工况在指定放宽量下的条件结果。产品与工况的交集、覆盖本行的工况组和本行总量可能重叠。任何两个下限均不可相加，组下限也不可作为本行实际产量。','']
        if not d['systems']:
            hint='没有同口径的企业产量分母。'if meta['enterprise_status']=='no_denominator'else'当前没有覆盖本行的企业约束。'
            doc+=[hint+'本行企业物量下限无法判定。','']
        for v in d['systems']:
            doc+=[f"### {clean(v['scope'])} 层 · {clean(v['unit'])}",'',
              f"原容差 {v['radius']:.6%}，仅本行允许范围 {fmt(v['lower'])} 至 {fmt(v['upper'])}。",'']
            if v['suspended']:doc+=['未进入联合求解的表项包括 '+clean('、'.join(v['suspended']))+'。其余量即使相容，也不能推出企业整体相容。','']
            if v['groups']:
                doc+=[table('适用范围','条件下限 / '+v['unit'],'组键'),'|---|---:|---|']
                selected=v['groups']
                if brief:
                    owned=[w for w in selected if w['type']=='own']
                    shared=[w for w in selected if w['type']=='shared']
                    selected=owned[:4]+sorted(shared,key=lambda w:(-w['increment'],w['group']))[:1]
                for g in selected:doc+=[table(g['name'],fmt(g['lower']),g['group'])]
                if len(selected)<len(v['groups']):doc+=['',f"此层共 {len(v['groups'])} 项，简版至多列四项本行约束与一项删除后偏差增量最大的共享约束。"]
                doc+=['']
            doc+=['额外工况检验单独计算。'+regime_line(v['regime']),'']
        if d['external']:
            doc+=['## 工程参照','',
             '以下结论适用于匹配到的技术集合。参考项目和生产地点不同，不能作为本件实测。三轴依次为清洗与净水、设备与能耗、过程损失。','']
            for k,v in d['external'].items():doc+=['- '+clean(v['title'])+'。'+regime_line(v)]
        doc+=['','来源键　'+clean('、'.join(d['sources'])),'','基准工况　'+clean(z['control'])]
    doc+=['','---','',f"运行 {clean(meta['label'])}，目录行键 {clean(p)}。该页为封存后另做的复核，未计入独立评分。",'',
        '交付摘要　'+meta['seal'],'','决策复算　'+meta['linked'],'','工况复算　'+meta['regimes'],'']
    return '\n'.join(doc).encode()

def pack(dataset,dest):
    d=dataset['meta'];rows=dataset['rows']
    overview=[['行号','标题','目录层级','年度依据','计算状态','行键','基准值','交付单位','优先项最坏差距按交付量',
      '归一值','参考单位','优先项最坏差距按参考量','基准最大贡献','补查优先项','使用相同向量行数','详情']]
    trials=[['行号','行键','试验','变量','端点','固定值','单位','直接使用','直接使用行数','补查原','补查新','首项原','首项新',
                  '稳定原','稳定新','固定工况改变对数','同步改变对数','分别改变对数','下限影响层数','依据说明','补件建议']]
    archive={}
    for pid,q in rows.items():
        card=f"rows/{int(q['line']):06d}.md"
        need(card not in archive,'duplicate row')
        archive[card]=article(d,pid,q,True)
        if 'score'in q:archive[f"details/{int(q['line']):06d}.md"]=article(d,pid,q)
        a=q.get('score')
        metrics=([a['reported'],'kg CO₂e/'+a['unit'],a['reported_gap'],a['normalized'],'kg CO₂e/'+a['basis'],
                 a['gap'],a['chief'],a['priority'],q['copies']]if a else ['']*9)
        overview.append([q['line'],q['name'],q['level'],q['year_basis'],q['status'],pid,*metrics,card])
        for m in q.get('tests',[]):
            trials.append([q['line'],pid,m['index'],m['key'],m['level'],m['value'],m['unit'],m['direct'],m['readers'],
                 *m['priority'],*m['leader'],*m['stable'],*[m['comparisons'].get(t,0)for t in
                 ['common_factors','same_switches','independent']],len(m['floors']),m['definition'],m['prompt']])
    archive.update({'catalog.csv':csv_bytes(overview),'tests.csv':csv_bytes(trials),'record.json':canonical(dataset)})
    archive['index.md']=('\n'.join(['# '+clean(d['heading'])+' 取证复核卡','',
        '先看 [全目录](catalog.csv)，再按行号回查。所有决策改变见 [逐行试验](tests.csv)。详情与输入指纹见 [完整记录](record.json)。',
        '','卡片只适用于指定登记工况，保留原始证据边界。送评材料保持不变。','']+
        ['- ['+str(c['line'])+'　'+clean(c['name'])+'](rows/'+format(int(c['line']),'06d')+'.md)'for c in rows.values()])+'\n').encode()
    archive['manifest.json']=canonical({f:sha(a)for f,a in archive.items()})
    mem=io.BytesIO()
    with zipfile.ZipFile(mem,'w')as z:
        for name,x in archive.items():
            info=zipfile.ZipInfo(name,(1980,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED
            z.writestr(info,x)
    dest.parent.mkdir(exist_ok=True,parents=True)
    put(dest,mem.getvalue())
    print(dest.name,dataset['stats'],sha(mem.getvalue()))

def export(run,linked,regimes,dest):
    need(run.resolve() not in dest.resolve().parents,'refuse to write inside delivery')
    pack(build(*bound(run,linked,regimes)),dest)
if __name__=='__main__':
    if len(sys.argv)!=5:raise SystemExit('fieldcards.py <run> <linked.json.gz> <regimes.json.gz> <cards.zip>')
    export(*map(Path,sys.argv[1:]))
