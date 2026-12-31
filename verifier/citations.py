"""Reconcile process references with the author's evidence register.

This is not a full-text search engine. A ledger observation is an author's
assertion. Its recorded scope can nevertheless contradict its attributed use.
"""
from __future__ import annotations
from collections import defaultdict, Counter
from math import fsum
import re
import unicodedata

from .facts import QUESTION, GAP, compact, number, same
from .tables import mapped, keyed
from .checks import _port_tokens


def citations(raw, book, pattern):
    for k in re.split(pattern, str(raw or "")):
        t=k.strip()
        if not t:continue
        if t in book:yield t,None;continue
        match=re.fullmatch(r"(.+?)\s*[(（]([^()（）]+)[)）]",t)
        if match and match[1] in book:yield match[1],match[2]
        else:yield t,None


def exclusive_forms(text):
    names=set()
    for match in re.finditer(r"(?:只支持|仅支持|仅适用(?:于)?|适用范围仅为|限用于|exclusively for|only valid for)\s*([^。；，,;.]{1,36})",str(text),re.I):
        raw=match[1]
        if not re.search(r"除外|以外|非|不含|except|other than",raw,re.I):names.update(_port_tokens(raw))
    return names


def direct_factor_quotes(text):
    """Single explicit mass-of-CO2 per physical denominator, never a CO2e aggregate."""
    body=unicodedata.normalize('NFKC',str(text or ""))
    for m in re.finditer(r"(?<![\d.\-])(\d+(?:\.\d+)?)\s*(t|kg|g)\s*CO2\s*/\s*(GJ|MJ|kWh|tkm|m3|kg|t)\b",body):
        # No chained lists, stated ranges, scientific notation or aggregate conversion.
        if re.search(r"[\d/–—~至及与和]\s*$",body[max(0,m.start()-3):m.start()]):continue
        yield number(m[1])*{"t":1000,"kg":1,"g":.001}[m[2]],m[3],m[0]


def ledger_checks(j,src,cfg,cases,inventory,procs,rows):
    spec=cfg.get("ledger")
    if not spec:return
    report=keyed(mapped(src,spec),["id"])
    book={k[0]:v for k,v in report.items()}
    links=defaultdict(list)
    dangling=defaultdict(list)
    exclusive=defaultdict(list)
    clashes=defaultdict(list)
    gas_basis=[]
    quotes=[]
    direct=defaultdict(list)
    matched_count=0
    cfg_proc=cfg["processes"]
    from .tables import entries
    raw={ref:r for ref,r in entries(src,cfg_proc)}
    local={cfg[k]["path"] for k in ("catalog","scope","inventory") if k in cfg}
    forms=cfg.get("scope",{}).get("notations",{})
    bykey={(x["subject"],x["scenario"]):x for x in cases.values()}
    for key,processes in procs.items():
        c=bykey.get(key)
        if not c:continue
        inv=inventory.get(key,{})
        form=_port_tokens(forms.get(inv.get("packaging"),inv.get("packaging")))
        for r in processes:
            if not r.get("source"):continue
            ids=list(citations(r['source'],book,cfg_proc.get('separators',r"[+;|]")))
            for sid,note in ids:
                link=dict(key=c['key'],subject=key[0],scenario=key[1],process=r["key"],label=r.get("label"),
                          qualifier=note,location=r["ref"],source=sid)
                if sid in local:j.metrics["internal_source_links"]+=1;continue
                hit=book.get(sid)
                if not hit:dangling[sid].append(link);continue
                matched_count+=1
                link["source_ref"]=hit["ref"]
                links[sid].append(link)
                text=hit.get("observation") or ""
                allowed=exclusive_forms(text)
                if allowed and form and not form & allowed:
                    exclusive[sid].append(dict(**link,form=sorted(form),only=sorted(allowed),
                                               inventory=inv["ref"],statement=text[:210]))
                if r.get("contribution") and number(r["contribution"]) and c.get("value"):
                    # A process can cite several sources. Absolute direct shares must *not* be summed over sources.
                    direct[sid].append(dict(key=c["key"],subject=key[0],ref=r["ref"],process=r["key"],
                            abs_share=abs(number(r["contribution"])/c["value"])))
                for cls in spec.get("materials",[]):
                    names=cls.get("target_tokens",[])
                    token=set(re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+",(r["label"] or "").casefold()))
                    if not token.intersection(names):continue
                    observed=hit.get("locator") or ""
                    if any(q in observed for q in cls["incompatible"]) and not any(q in observed for q in cls["compatible"]):
                        clashes[(sid,cls["role"])].append(dict(**link,source_heading=observed[:120]))
                gas=cfg_proc.get("per_gas","").replace("{gas}","CO2")
                concentration=raw[r["ref"]].get(gas)
                if not concentration:continue
                if re.search(r"(?:CO[₂2]\s*(?:eq|e\b|当量)|温室气体当量)",text,re.I) and not re.search(r"不采用|不用|未用|未使用|未计|未采纳",text):
                    gas_basis.append(link)
                if len(ids)==1:
                    candidates=list(direct_factor_quotes(text))
                    if len(candidates)==1 and candidates[0][1]==r["unit"]:
                        value,unit,quoted=candidates[0]
                        observed=number(concentration)
                        quotes.append(dict(**link,excerpt=quoted,observed=observed,normalized_kg=value,denominator=unit))
                        if not same(observed,value):
                            rows.flag("SOURCE_CO2_UNIT",c,[hit["ref"],r["ref"]],quoted,observed,value,QUESTION)
    j.proofs["evidence_bindings"]=dict(source_uses=dict(links),direct_exposure=dict(direct),factor_quotes=quotes,
                                      ambiguous_ghg_basis=gas_basis,exclusive=dict(exclusive))
    j.metrics["ledger_rows"]=len(book)
    j.metrics["process_citations_traced"]=matched_count
    j.metrics["process_citations_unresolved"]=sum(map(len,dangling.values()))
    j.metrics["explicit_factor_comparisons"]=len(quotes)
    for sid,group in dangling.items():
        j.finding("LEDGER_KEY",GAP,[r["subject"]for r in group],[r["location"] for r in group],
                  "部分过程来源键未能唯一定位到本份证据表。","核查是否引用派生表、别名或组合键。",details=dict(key=sid,n=len(group)))
    for sid,group in exclusive.items():
        j.finding("SOURCE_ROUTE",QUESTION,[r["subject"]for r in group],[p for r in group for p in (r["source_ref"],r["location"],r["inventory"])],
                  "过程引用的证据中存在限定包装或路线的句子，当前建模形态不在该限定内。",
                  "按具体参数区分可共享前段和受限定的后段。复合引文可能只用于共同前段，不据此认定工艺已错。",
                  details=dict(n=len(group),sample=group[:2]))
    for (sid,role),group in clashes.items():
        j.finding("SOURCE_MATERIAL",QUESTION,[r["subject"]for r in group],[p for r in group for p in (r["source_ref"],r["location"])],
                  "过程对象与所引来源标题指向不同材料。","若为已声明的跨原料压力测试，请保留其边界并核实未进入基准。若为直接取值，请重新核实可迁移性。",
                  details=dict(role=role,key=sid,examples=group[:3]))
    if gas_basis:
        j.finding("EMISSION_MEASURE",QUESTION,[r["subject"]for r in gas_basis],[p for r in gas_basis for p in (r["source_ref"],r["location"])],
                  "以二氧化碳基本流表达的过程引用了含有当量措辞的资料。",
                  "核实实际所取列为单一气体质量还是综合当量，防止一项重复表征。资料附有多列时应分开辨认。",details=gas_basis[:2])
