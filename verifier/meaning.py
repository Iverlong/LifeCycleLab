"""Schema-neutral linkage and conservative semantic checks, including unknowns."""
from __future__ import annotations
import re
from collections import defaultdict, Counter
from math import fsum

from .checks import check_catalog, evidence
from .facts import ERROR, GAP, QUESTION, compact, as_unit, number, same, Insufficient
from .tables import mapped, registry, period_rules, catalog, keyed


def by_subject(table):
    return {k[0]:v for k,v in keyed(table,["subject"]).items()}


def affirmative(text,terms):
    """Only independent clauses. No effective zero, date, ownership or missing claim is inferred."""
    for chunk in re.split(r"[;；，。？！\n]",str(text or "")):
        if re.search(r"无法|未知|待核|不确定|不详|可能|未证|线索|暂按|假设|若|除外|not confirmed|unknown|conditional|possibly",chunk,re.I):
            continue
        for term in terms:
            if term.casefold() in chunk.casefold():yield chunk[:130]; break


def semantic_hints(j, rules, roster, scope, procs, base):
    """An optional vocabulary links affirmative mentions to evidence of material / operation use.

    Positive omissions may simply reflect aggregation. Do not infer absence of
    chemistry from marketing terms or require a new process for every keyword.
    """
    matches=[]
    for c in base.values():
        pid=c["subject"]
        if pid not in roster:continue
        product=roster[pid]
        note=scope.get(pid,{})
        processes=procs.get((pid,c["scenario"]),[])
        for rule in rules:
            sample=[]
            for record,col in [(product,k) for k in ("variant","note")]+[(note,"notes")]:
                for clause in affirmative(record.get(col),rule["mentions"]):
                    sample.append((record["ref"],clause))
            if not sample:continue
            expected={compact(t) for t in rule.get("tokens",[])}
            found=[]
            for p in processes:
                if not p.get("activity") or number(p["activity"])<=0:continue
                words={compact(t)for t in re.findall(r"[A-Za-z0-9_\-]+|[\u4e00-\u9fff]+",p.get("label") or "")}
                # Matching a product name at the reference process does not count as a distinct operation.
                if (p["label"] or "").startswith(pid):continue
                if expected & (words|{compact(p["key"])}):found.append(p["ref"])
            conflict=bool(found) if rule.get("forbid") else not found
            if conflict and processes:
                matches.append(dict(rule=rule["meaning"],kind=rule["kind"],subject=pid,seen=bool(found),
                                    source=sample[0][0],clause=sample[0][1],process=found or [processes[0]["ref"]]))
    j.proofs["semantic_attention"]=matches
    for kind in sorted({t["kind"] for t in matches}):
        hits=[t for t in matches if t["kind"]==kind]
        j.finding("SEMANTIC_"+kind.upper(),QUESTION,[x["subject"]for x in hits],
                  [p for x in hits for p in [x["source"],*x["process"]]],
                  "目录或建模说明中的明示内容与可单独辨认的过程或物料有待对照。只作词项筛查，不推断实际缺失。",
                  "说明是已包含在合并工序、作为未量化项、适用对象不同，还是确有错配。不要为匹配名称凭空添加过程。",
                  details=hits[:8])


def connect(j,src,cfg,cases,base,inv,procs,rows):
    products=by_subject(mapped(src,cfg["products"]))
    cat=catalog(src,cfg["catalog"])
    roster=by_subject(cat)
    scope=by_subject(mapped(src,cfg["scope"])) if cfg.get("scope") else {}
    book=registry(src,cfg["registry"]) if cfg.get("registry") else {}
    facilities={v["id"]:v for v in mapped(src,cfg["sites"])} if cfg.get("sites") else {}
    orders=period_rules(src,cfg.get("constraints"))
    model={v["subject"]:v for v in base.values()}
    j.metrics["registered_sources"]=len(book)
    j.proofs["evidence_registry"]=book
    j.proofs["scope_observations"]=orders
    j.metrics["inventory_rules"]=len(orders)
    j.metrics["reported_dispositions"]=len(products)
    j.metrics["report_with_number"]=sum(t.get("reported") is not None for t in products.values())
    j.metrics["unmodelled_catalogue_ids"]=len(set(roster)-set(model))
    j.proofs["unmodelled"]=[dict(id=k,ref=products.get(k,{}).get("ref"),reason=products.get(k,{}).get("issues"))
                            for k in sorted(set(roster)-set(model))]
    items=[]
    comparison={}
    keys=[]
    unbound=[]
    mismatched=[]
    for pid,row in products.items():
        record=dict(row)
        b=model.get(pid)
        original=roster.get(pid,{})
        choice=scope.get(pid,{})
        record["has_model"]=bool(b and b.get("value") is not None)
        items.append(record)
        if "index" in row and row["index"]:
            used=[x.strip() for x in str(row["index"]).split("|") if x.strip()]
            for k in used:
                keys.append(dict(subject=pid,source=k,ref=row["ref"],direct_use=False))
            if set(original.get("sources") or [])!=set(used):
                mismatched.append(dict(id=pid,source=original.get("sources"),cited=used,
                                     refs=[original.get("ref"),row["ref"]]))
        if not b or "value" not in b:
            if row.get("reported") is not None:
                rows.flag("UNBOUND_CLAIM",row,[row["ref"]],"reported",row.get('reported'),None,GAP)
            continue
        if (pid,b["scenario"]) not in inv:continue
        a=inv[pid,b["scenario"]]
        refs=[row["ref"],a["ref"],b["ref"]]
        for k,dst in (("method","method"),("scenario","scenario"),("path","path")):
            if k in row and dst in b:rows.eq("CLAIM_TARGET",row,refs,k,row[k],b[dst],numeric=False)
        rows.eq("PRODUCT_RESULT",row,refs,"reported",row.get("reported"),b.get("value"))
        aliases=cfg.get("scope",{}).get("notations",{})
        pack=aliases.get(a.get("packaging"),a.get("packaging"))
        record.update(unit=cfg["inventory"].get("net_unit"),amount=a.get("net"),
                      per_piece=b["basis"] in cfg.get("case_terms",{}).get("piece",["piece"]),packaging=pack)
        if choice:
            for left,right in (("route","recipe"),("packaging","packaging")):
                if choice.get(left) and a.get(right):
                    rows.eq("SCOPE_APPLIED",row,refs+[choice["ref"]],left,choice[left],a[right],numeric=False,status=QUESTION)
            if a.get("count") and choice.get("count"):
                rows.eq("COUNT_APPLIED",row,refs+[choice["ref"]],"count",a["count"],choice["count"],status=QUESTION)
            if choice.get("sources") and row.get("sources") and row["sources"]!=choice["sources"]:
                rows.flag("SOURCE_LOCATOR",row,refs+[choice["ref"]],"sources",row["sources"],choice["sources"],QUESTION)
        if "volume_value" in row and row["volume_value"] is not None:
            try:
                v=as_unit(a["net"],record["unit"],cfg["products"]["net_basis"])
                if v<=0:raise Insufficient("非正净量")
                rows.eq("NORMALIZED_RESULT",row,refs,"volume_value",row["volume_value"],b["value"]/v)
            except (ValueError,KeyError,TypeError):
                rows.flag("VOLUME_UNKNOWN",row,refs,"basis",a.get("net"),None,GAP)
        if original.get("category") and row.get("status") and a.get("net") and record.get("unit"):
            family=" / ".join([original["category"],row["status"]])
            basis=f"{number(a['net']):g} {record['unit']} / {b['basis']}"
            comparison[pid]=(family,basis)
        if facilities and a.get("site"):
            f=facilities.get(a["site"])
            if not f or pid not in (f.get("bound") or []):
                unbound.append(dict(subject=pid,stated=a["site"],status=(f or {}).get("status"),
                                    refs=[a["ref"],(f or {}).get("ref")],in_registry=f is not None))
    check_catalog(j,cat,items)
    if book:evidence(j,keys,book)
    j.metrics["evidence_keys_traced"]=len(keys)
    if mismatched:
        j.finding("ORIGINAL_INDEX",QUESTION,[x["id"]for x in mismatched],[r for x in mismatched for r in x["refs"]],
                  "原始证据索引和交付引用集合不同。","核对增减的资料和依据，不把索引本身等同于原件。",details=mismatched[:3])
    if unbound:
        j.proofs["conditional_site"]=unbound
        sites=Counter(x["stated"]for x in unbound)
        j.finding("CONDITIONAL_SITE",GAP,[x["subject"]for x in unbound],[r for x in unbound for r in x["refs"]],
                  "原始设施表未明确绑定部分基准工况所采用的对象与地点。编号出现不代表绑定，也不排除另有批次资料。",
                  "核查基准落点、采购运输和地区因子的联动，按证据分别保留批次与条件场景。",details=dict(conditional_counts=dict(sites)))
    if orders and not cfg.get("joint"):
        j.finding("AGGREGATION_SCOPE",GAP,list(roster),[x["ref"]for x in orders],
                  "可见总量记录尚未与完整、同口径、允许使用的成员权重建立可验证映射。未把销售、产能、采购额或目录条数当作实物产量。",
                  "核对计量单位、分母与可联立范围。共享参数共存性可以单独检验，不能据此推断年度企业排放。",
                  details=[dict(unit=x["raw_unit"],period=x["period"],may_allocate=x["allocation_permission"],
                                limitation=x["rule"]) for x in orders[:8]])
    semantic_hints(j,cfg.get("vocabulary",[]),roster,scope,procs,base)
    return products,roster,scope,comparison


def residuals(j,base):
    keys={k:c["subject"] for k,c in base.items()}
    parts=[]
    for rows in j.proofs.get("partial_mass",{}).values():
        for z in rows:
            if z["case"] in keys and z.get("share") is not None and z["share"]>1.e-8:
                parts.append(dict(subject=keys[z["case"]],ref=z["ref"],field=z["residual"],fraction=z["share"]))
    parts.sort(key=lambda x:(-x["fraction"],x["subject"]))
    if parts:
        j.finding("RESIDUAL_BASIS",QUESTION,[x["subject"] for x in parts],[x["ref"] for x in parts],
                  "物料账存在归入余量的正质量，余量可能含未拆分的水或已知组分。按差定义的闭合不独立验证组成。",
                  "区分已知投料、未识别成分、工艺水与成品含水，核查其中有依据且影响大的部分是否进入模型。不能把余量全算成某一种原料。",
                  details=dict(examples=parts[:3],n=len(parts)))
