"""Look for distinct physical quantities near a source anchor. Never auto-complete a formula."""
from __future__ import annotations
from collections import defaultdict, Counter
import math
import unicodedata
import re
from ..facts import QUESTION, GAP, number
from ..tables import mapped
from .paper import pull

# General concept classes constrain candidate retrieval, not acceptance. They do
# not map text to process IDs. Multiple rows can be alternatives or subtotals.
UNITS=r"kg|mg|g|ha|hm2|亩|公顷|千克|公斤|克|吨|t|平方米|m2|m3|立方米|L|mL|升|kWh|千瓦时|度电|MWh|GJ|MJ|kJ|千焦|兆焦|吨公里|tkm|公里|km|%"
UNIT=re.compile(r"(?<![a-zA-Z])(?:"+UNITS+r")(?![a-zA-Z])")
QUANTITY=re.compile(r"(?<![.\d])(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?(?![\d.])")
DOMAIN={
 "energy":r"耗能|能源|用电|电量|电力|供电|供热|供气|蒸汽|热量|耗电|燃油|燃气|燃料|电耗|天然气|energy|power|fuel|heat|electric|steam|[GMk]J|kWh",
 "water":r"用水|取水|排水|供水|中水|补水|冷却水|废水|污水|新鲜水|循环水|water|effluent|irrigat|灌溉",
 "mass":r"产量|产出|原料|材料|用量|消耗量|产能|原辅|辅料|物料|添加|进料|投入|废料|收率|单产|投入量|yield|feed|input|material|output|scrap",
 "emissions":r"排放|温室|气体|碳足迹|二氧化|emission|CO2|N2O|CH4|GWP",
 "nutrient":r"氮|肥料|农肥|施肥|施用|有机肥|无机肥|养分|尿素|fosfat|fertili|nitrogen|manure|urea|protein|营养|蛋白质",
 "transport":r"运距|里程|周转量|运输|公路|货运|distance|transport|freight|logistics",
 "waste":r"污泥|固废|废弃|损耗|危废|处置|废水|处理量|废料|waste|sludge|disposal|loss|reject",
 "surface":r"面积|占地|用地|涂层|厚度|area|land use|coating|thickness",
}
TAGS={k:re.compile(v,re.I) for k,v in DOMAIN.items()}
# A structural signal for a second, separately quantified operation. Only its
# presence and location are reported. A label match never proves undercount.
MODIFIER=re.compile(r"另(?:计|加|补|施|需|有)|再(?:加|补|施|次)|额外|后续|补充|分次|分期|分段|阶段|工段|工序|初期|中期|后期|二次|三次|第[一二三四五六\d]+(?:次|阶段)|其他|其它|其中|不含|此外|外购|购入|自备|回用|排出|回收|处理|复合|additional|further|subsequent|separate|excluding|including|second|phase|stage|auxiliary|imported|recycled|reused",re.I)
AMOUNT=re.compile(r"金额|净利|费用|收入|人民币|万元|美元|股票|售价|价格|revenue|price|cost|USD",re.I)


def normalized(x):
    return re.sub(r"[ \t]+"," ",unicodedata.normalize("NFKC",str(x or ""))).strip()


def numbers(text):
    values=set()
    for m in QUANTITY.finditer(text):
        raw=m[0].replace(",","")
        if len(raw)>12 or (raw.isdigit() and len(raw)>=9):continue
        n=number(raw)
        if n>0 and not (n.is_integer() and 1800<=n<=2200 and len(raw)==4):
            values.add(n)
    return values


def domains(s):
    return {k for k,p in TAGS.items() if p.search(s)}


def words(s):
    result=set(re.findall(r"[a-z]{4,}",s.lower()))
    for t in re.findall(r"[\u4e00-\u9fff]{2,}",s):
        result.update(a+b for a,b in zip(t,t[1:]))
    return result


def line_info(n,text):
    original=unicodedata.normalize("NFKC",text).expandtabs(4)
    cols=[m.start()for m in QUANTITY.finditer(original)]
    table=len(re.findall(r" {2,}",original.strip()))>=1
    text=normalized(text)
    return dict(pos=n,column_offsets=cols,table=table,label=any(c.isalpha() for c in text),values=numbers(text),tags=domains(text),units=set(UNIT.findall(text)),
                modifiers=set(MODIFIER.findall(text)),words=words(text),money=bool(AMOUNT.search(text)))


def column_evidence(data,ix,k):
    """Only align numeric columns under a physical unit; never infer an amount from whitespace."""
    if ix==k:return False
    a,b=data[ix],data[k]
    if not a["table"] or not b["table"] or a["money"] or b["money"]:return False
    if not (a["label"] and b["label"]) or not a["column_offsets"] or not b["column_offsets"]:return False
    if len(a["column_offsets"])!=len(b["column_offsets"]):return False
    if any(abs(u-v)>3 for u,v in zip(a["column_offsets"],b["column_offsets"])):return False
    # A nearby title with units helps only while there is no intervening unit change.
    section=data[max(0,min(ix,k)-3):max(ix,k)+1]
    units=[r["units"] for r in section if r["units"]]
    if not units or not set.intersection(*units) or any(t["money"] for t in section):return False
    return True


def scan(text,claim,extra=None):
    """Match textual quantities only. 'new' means absent from the source note."""
    note=line_info(0,claim)
    if not note["values"]:return []
    data=[line_info(n+1,s) for n,s in enumerate(text.splitlines()) if s.strip()]
    anchors=[]
    for ix,r in enumerate(data):
        if r['money']:continue
        match=note["values"]&r["values"]
        if not match:continue
        near=data[max(0,ix-1):ix+2]
        same_words=note["words"] & set.union(*(n["words"]for n in near))
        shared=note["tags"] & set.union(*(n["tags"]for n in near))
        units=note["units"] & set.union(*(n["units"]for n in near))
        distinctive=any((not a.is_integer()) or a>=10 for a in match)
        if not (same_words or shared or units):continue
        if not distinctive and len(match)<2 and len(same_words)<2:continue
        strength=2*min(len(match),3)+min(len(same_words),3)+int(bool(units))+int(bool(shared))
        anchors.append((ix,strength,match))
    candidates={}
    for ix,score,match in anchors:
        anchor=data[ix]
        start=max(0,ix-6)
        for k in range(start,min(len(data),ix+7)):
            b=data[k]
            unique=b["values"]-note["values"]
            if not unique or b["money"]:continue
            if len(b["values"])>15:continue
            before=data[max(0,k-2):k]
            context=[b] if b["tags"] and b["units"] else before+[b]
            all_tags=set.union(*(x["tags"]for x in context))
            all_units=set.union(*(x["units"]for x in context))
            agree=all_tags & (note["tags"]|anchor["tags"])
            shared=all_units & (anchor["units"]|note["units"])
            direct=(b["tags"] & (note["tags"]|anchor["tags"]))
            new_term=b["modifiers"]-(note["modifiers"]|anchor["modifiers"] if ix!=k else note["modifiers"])
            aligned=column_evidence(data,ix,k)
            if aligned:
                new_term=new_term | {"numeric_column"}
                for entry in data[max(0,min(ix,k)-3):min(ix,k)+1]:
                    all_units.update(entry["units"])
                shared=all_units & (anchor["units"]|note["units"])
            # Quantity relevant to the line or a preceding header is necessary.
            if not (all_units or (direct and new_term)):continue
            if not (agree or shared or aligned):continue
            if ix==k and not new_term:continue
            if b["tags"] and not direct and not shared and not aligned:continue
            if not (new_term or direct or (b["units"] & shared and len(match)>1)):continue
            if all(x<=3 and x.is_integer()for x in unique) and not b["units"]:continue
            evidence=(int(bool(new_term)),int(bool(direct)),int(bool(b["units"])),score,-abs(k-ix))
            other=set(extra or [])&unique
            proof=dict(anchor_line=anchor["pos"],line=b["pos"],matched=sorted(match)[:5],
                further=sorted(unique)[:6],units=sorted(all_units),units_on_line=sorted(b["units"]),
                under_header=not bool(b["units"]) and bool(all_units),tags=sorted(agree),signals=sorted(new_term),
                also_in_related_notes=sorted(other),header_candidates=[x["pos"]for x in (data[max(0,min(ix,k)-3):min(ix,k)+1] if aligned else before) if x["units"] or x["tags"]])
            if b["pos"] not in candidates or evidence>candidates[b["pos"]][0]:candidates[b["pos"]]=evidence,proof
    return sorted(candidates.values(),key=lambda z:(tuple(-x for x in z[0]),z[1]["line"]))


def align(j,src,cfg):
    if not (cfg.get("receipts") and cfg.get("ledger") and cfg.get("document_policy")):return
    book={r["id"]:r for r in mapped(src,cfg["ledger"])}
    uses=j.proofs.get("evidence_bindings",{}).get("source_uses",{})
    by_source=defaultdict(list)
    by_process=defaultdict(set)
    for sid,links in uses.items():
        for q in links:by_process[q["subject"],q["scenario"],q["process"]].add(sid)
    pages=[]
    scans=[]
    coverage=Counter()
    for item,available in pull(src,cfg):
        pages.append(item)
        coverage[item["status"]]+=1
        sid=item["id"]
        ledger=book.get(sid)
        recipients=uses.get(sid,[])
        current=[x for x in recipients if x["scenario"]==cfg.get("base")]
        if not current or not ledger or not available:continue
        note=normalized(ledger.get("observation"))
        other={z for r in current for z in by_process[r["subject"],r["scenario"],r["process"]] if z!=sid}
        linked_numbers=set()
        for otherid in other:linked_numbers.update(numbers(normalized(book.get(otherid,{}).get("observation"))))
        for page,text in available.items():
            hits=scan(text,note,linked_numbers)
            pointer=f'{item["path"]}#page={page}'
            scans.append(dict(source=sid,ref=pointer,candidates=len(hits),claim=ledger['ref']))
            for signal,t in hits:
                ref=f'{pointer}&line={t["line"]}'
                record=dict(source=sid,location=ref,anchor=f'{pointer}&line={t["anchor_line"]}',
                            fingerprint=item["sha"],ledger=ledger["ref"],register=item["ref"],**t)
                by_source[sid].append((signal,record))
    j.proofs["page_availability"]=pages
    j.proofs["page_checks"]=scans
    j.metrics.update(dict(register_rows_seen=len(pages),physical_pages_read=sum(len(r["pages"]) for r in pages),
                          linked_page_checks=len(scans),page_candidates=sum(len(t)for t in by_source.values())))
    result=[]
    for sid,rows in sorted(by_source.items()):
        targets=[x for x in uses[sid] if x["scenario"]==cfg.get("base")]
        records=[item for _,item in sorted(rows,key=lambda x:(tuple(-v for v in x[0]),x[1]["location"]))]
        head=records[0]
        refs=[r for x in records for r in (x["location"],x["anchor"],x["ledger"],x["register"])]
        refs.extend(x["location"] for x in targets)
        evidence=dict(key=sid,root=head["fingerprint"],examples=records[:3],rows=len(records),
            process_keys=sorted({x["process"]for x in targets}),linked_process=targets[0]["location"])
        result.append(dict(source=sid,source_hash=head["fingerprint"],targets=targets,candidates=records))
        j.finding("PAGE_CONTEXT",QUESTION,[t["subject"]for t in targets],refs,
            f"同一物理页可定位来源摘录中的数值。附近另有 {len(records)} 行出现摘录未列的量，可能涉及其他阶段、并列选项或不同分母。",
            "先查表头、单位、适用对象、批次和脚注。沿源表→取值/折算→实际过程追踪，区分已含、可并计、互斥、口径不符或确有遗漏。仅凭数字相近不可入模。多支路合计应与独立总量核对。",
            details=evidence)
    j.proofs["context_candidates"]=result
    j.proofs["page_status"]=dict(coverage)
    if (not scans and uses) or any(t.get("unreadable") for t in pages):
        unreadable=[x["ref"]for x in pages if x.get("unreadable")]
        j.finding("TEXT_COVERAGE",GAP,[],unreadable or [cfg["receipts"]["path"]],
            "部分文字层或基准过程的原件页缺乏可核对的内容。","检查原页和许可范围，图像或不明确的页码不能按已核验证据使用。",
            details=dict(by_status=dict(coverage)))
