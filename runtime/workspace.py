"""Read only the enterprise contract. Unknown data is not searched for by traversing siblings."""
from datetime import date
import csv,io,json,re,yaml,hashlib
from pathlib import Path
from core.contract import name,tag,require,digest,ContractError

FILES=('enterprise-context.yaml','catalog.csv','evidence/shared-evidence-index.yaml')
BLOCKED=re.compile(r'(?:\bEPD\b|\bPCF\b|核查声[明眀]|产品环境声明|环境产品声明|碳标[签籤]|产品碳足[迹跡]|(?:product|verified)\s+carbon\s+footprint)',re.I)
def sha(b):return hashlib.sha256(b).hexdigest()

def owned(root,leaf):
    root=Path(root).resolve(strict=True)
    p=(root/leaf).resolve(strict=True)
    require(p.is_relative_to(root) and p.is_file(),'input path outside declared workspace')
    return p


def fetch(root):
    return {k:owned(root,k).read_bytes() for k in FILES}


def words(x):
    if isinstance(x,list):return [str(t).strip()for t in x if str(t).strip()]
    return [v.strip()for v in re.split('[|,、;；]',str(x or ''))if v.strip()]


def pick(m,*keys):
    return next((str(m.get(k) or '').strip()for k in keys if str(m.get(k) or '').strip()),'')


def dt(t):
    if t is None or str(t).strip().lower() in ('','unknown','null','none','unspecified','不详'):return None
    try:return date.fromisoformat(str(t).strip()[:10])
    except ValueError:raise ContractError('malformed cutoff')


def provenance(entry,cutoff):
    fields=('title','url_or_ref','source_id','evidence_domain','evidence_id','artifact_type','holdout_status')
    if entry.get('excluded_reason') or entry.get('holdout_status') in ('blind_blocked','blocked'):return 'ineligible'
    if BLOCKED.search(' '.join(str(entry.get(k,''))for k in fields)):return 'protected'
    rights=entry.get('rights')or {}
    if not isinstance(rights,dict) or rights.get('compute')is not True or rights.get('parse')is False:return 'rights'
    if cutoff:
        try:q=dt(entry.get('published_date'))
        except ContractError:return 'undated'
        if q is None or q>cutoff:return 'outside_window'
    return None


def load(data):
    require(set(data)==set(FILES),'three-file contract')
    ctx=yaml.safe_load(data[FILES[0]].decode('utf-8-sig'))
    ix=yaml.safe_load(data[FILES[2]].decode('utf-8-sig'))
    entity=name(pick(ctx,'enterprise_id'))
    for k in ('enterprise_id','context_revision'):
        if k in ix and k in ctx:require(str(ix[k])==str(ctx[k]),'mismatched '+k)
    alerts=[];raw={k:sha(b)for k,b in data.items()}
    for k in FILES[1:]:
        known=(ctx.get('frozen_files')or {}).get(k)
        if known:require(known.removeprefix('sha256:')==raw[k],'frozen file mismatch '+k)
        else:alerts.append('no_input_digest/'+k)
    reader=csv.DictReader(io.StringIO(data[FILES[1]].decode('utf-8-sig'),newline=''))
    require(reader.fieldnames and len(set(reader.fieldnames))==len(reader.fieldnames),'duplicate header')
    rows=list(reader)
    require(rows and all(None not in r and None not in r.values() for r in rows),'malformed CSV')
    for schema in ('catalog_scope','catalog'):
        spec=ctx.get(schema)
        if not isinstance(spec,dict):continue
        for key in ('row_count','total_rows','rows'):
            size=spec.get(key)
            if size is not None:require(len(rows)==(len(size)if isinstance(size,list)else int(size)),'catalog count mismatch')
    header=pick(ctx,'reference_year')
    years=[pick(row,'reference_year')for row in rows]
    if not header:
        require(all(years)and len(set(years))==1,'missing or ambiguous reference year')
        alerts.append('year_from_complete_catalog')
    year=name(header or years[0])
    require(year.isdigit() and len(year)==4,'reporting year required')
    require(all(v==year for v in [*years,pick(ix,'reference_year')]if v),'year mismatch')
    dates=[dt(v.get('cutoff_date'))for v in [ctx,ctx.get('blind_policy')or {},ix,ix.get('blind_policy')or {},*rows]]
    cutoff=min([d for d in dates if d],default=None)
    cards={};blocked=[];restricted=set();seen=set()
    for entry in ix.get('items',[]):
        ident=pick(entry,'evidence_id','id')
        require(not ident or ident not in seen,'duplicate source ID')
        seen.add(ident)
        reason=provenance(entry,cutoff)
        if ident and (reason in ('protected','ineligible') or BLOCKED.search(' '.join(str(entry.get(t,''))for t in ('applicability','source_anchor','limitations','locator')))):
            restricted.add(ident)
            reason=reason or 'protected'
        if not ident or reason:
            blocked.append(dict(token=tag('skip',ident),reason=reason or 'no_id'));continue
        require(ident not in cards,'duplicate source')
        safe=entry.get('rights',{}).get('display')is True
        if not safe:
            blocked.append(dict(token=tag('skip',ident),reason='display'));continue
        anchor=pick(entry,'source_anchor','locator','url_or_ref')
        if not anchor or BLOCKED.search(anchor):
            blocked.append(dict(token=tag('skip',ident),reason='no_usable_anchor'));continue
        cards[ident]=dict(locator=anchor,basis=pick(entry,'title','applicability') or '目录所引事实',
             limitations=pick(entry,'limitations')or '缺少同口径现场绑定',permission='local',
             published=str(entry.get('published_date')or 'unknown'),url=pick(entry,'url_or_ref'),
             domain=pick(entry,'evidence_domain')or 'unclassified',original_id=ident)
    refs={};ids=set()
    for offset,row in enumerate(rows,2):
        code=name(pick(row,'product_id','sku_id','id'))
        require(code not in ids,'duplicate catalog key')
        ids.add(code)
        key=tag('u',entity,year,code)
        caption=name(pick(row,'name','product_name','product','title'))
        fields={k:pick(row,k)for k in (
            'family','variant','category','subcategory','record_level','product_type','annual_report_pages',
            'official_menu','specification','net_volume_ml','volume_ml','net_volume_l','net_weight_g',
            'net_mass_g','weight_g','net_weight_kg','net_content','packaging','package_type','packaging_type',
            'material','storage','flavor','year_basis','source_evidence_ids','evidence_ids','source_evidence_id',
            'reference_year','category_name','product_family','unit','package_size','product_category',
            'pack_type','package_material','net_content_ml','net_content_g','brand','size','spec','year_status',
            'is_sugar_free','ingredient_list','product_line','product_series','net_content_value','net_content_unit',
            'sub_category','net_amount','net_unit','portfolio_scope')}
        for dst,alias in [('subcategory','sub_category'),('net_content_value','net_amount'),('net_content_unit','net_unit')]:
            if fields[alias]:
                require(not fields[dst] or fields[dst]==fields[alias],'aliased fields disagree')
                fields[dst]=fields[alias]
        source_fields=('source_evidence_ids','evidence_ids','source_evidence_id')
        require(not BLOCKED.search(' '.join([caption,*[v for k,v in fields.items()if k not in source_fields]])),'restricted catalog fields')
        if fields['reference_year']:require(fields['reference_year']==year,'row year mismatch')
        evidence=sorted({t for k in source_fields for t in words(fields[k])})
        protected=[e for e in evidence if e in restricted or BLOCKED.search(e)]
        good=sorted(set(evidence)&set(cards))
        declared=pick(fields,'year_basis','year_status')
        level=fields['record_level']
        category=pick(fields,'category','product_category','category_name','product_type')or '未分类'
        hold=None
        if protected:
            # No field-level provenance on a mixed row. Keep only an opaque identity for coverage.
            hold='来源含需隔离的资料，无法证明各字段独立。请补不含结果标签的同款独立商品记录。'
            code=tag('held',key);caption='待独立取证 · '+key[-6:];category='未确证'
            fields={k:''for k in fields};level='未核';declared='待核';good=[]
        elif evidence and not good:
            hold='目录行没有通过准入的来源。请补具有使用权的商品记录。'
        if level in ('品牌','brand') and not hold:hold='只有品牌，缺少可以识别工艺的产品类别与实物信息。'
        for k in source_fields:fields.pop(k,None)
        yeartext=declared
        limited=level in ('系列','品牌','品类','family','brand','category','历史规格','计划规格')
        direct_year=bool(re.fullmatch(r'(?:当年产品有据|当年规格有据|年度产品有据|当年单品有据|confirmed|product_confirmed|'+year+r'年有据)',yeartext,re.I))
        usable=bool(good and set(evidence)<=set(cards) and not hold)
        annual=direct_year and usable and not limited
        refs[key]=dict(id=key,code=code,name=caption,group=category,year=year,line=offset,annual=annual,
                annual_group_only=direct_year and usable and limited,quarantine=len(protected),hold=hold,
                fields={k:v for k,v in fields.items()if v},year_basis=yeartext or '未核',
                direct=good,unavailable=len(set(evidence)-set(good)),level=fields['record_level']or '未知粒度')
    summary=dict(entity=entity,year=year,heading=pick(ctx,'legal_entity','enterprise_name')or entity,
        protected_answer_filter=True,cutoff=cutoff.isoformat()if cutoff else None,raw=raw,alerts=alerts,
        rows=len(rows),with_dated_support=sum(r['annual']for r in refs.values()),
        year_source='enterprise-context'if header else 'unanimous_catalog',
        quarantined_rows=sum(bool(t['quarantine'])for t in refs.values()),
        on_hold=sum(bool(t['hold'])for t in refs.values()),
        scope_evidence_only=sum(t['annual_group_only'] for t in refs.values()),
        screened_out=blocked,admitted=len(cards),rights='local_only',ignored_fields=sorted(set(reader.fieldnames)-set(fields)-set(source_fields)-{
                'product_id','sku_id','id','name','product_name','product','title','status','blind_policy_ref','blind_mode'}))
    return dict(intake=summary,catalog=dict(sorted(refs.items())),references=cards,context=ctx)


def bind(library,workspace):
    for k,v in workspace['references'].items():library.source('record/'+k,**v)
    for k,row in workspace['catalog'].items():
        library.source('catalog/'+k,locator='catalog.csv / '+row['code']+' / '+str(row['line']),
            basis='委托目录标识及显式规格。年证单独判断。',permission='local',
            limitations='不把款型、系列或占位行认作已售SKU。行号按记录含表头。')
        row['sources']=tuple(['catalog/'+k]+['record/'+x for x in row['direct']])

