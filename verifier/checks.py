"""Compare declared object identity, reference amount, material accounts and evidence scope."""
from __future__ import annotations

from collections import defaultdict
import re
from math import fsum
from .facts import GAP, ERROR, QUESTION, compact, number, unit, as_unit, same, Insufficient


def _port_tokens(text):
    """Only physical package forms. A word in the product's trade name is never an instruction."""
    tokens=set()
    for cls,pattern in (
        ("bottle",r"瓶|(?<![a-z])bottles?(?![a-z])"),
        ("can",r"罐|听装|(?<![a-z])cans?(?![a-z])"),
        ("carton",r"纸盒|纸箱|砖包|盒装|^盒$|(?<![a-z])cartons?(?![a-z])"),
        ("bag",r"袋|(?<![a-z])(?:bags?|pouches|pouch)(?![a-z])"),
        ("cup",r"杯|(?<![a-z])cups?(?![a-z])"),
        ("drum",r"桶|(?<![a-z])drums?(?![a-z])"),
        ("roll",r"卷装|(?<![a-z])rolls?(?![a-z])"),
        ("bulk",r"散装|(?<![a-z])bulk(?![a-z])"),
    ):
        if text and re.search(pattern,str(text),re.I):
            tokens.add(cls)
    return tokens


def _identity(j, src, item, names):
    pid=item['subject']
    left,right=compact(src.get('name')), compact(item.get('name'))
    refs=[src['ref'],item['ref']]
    if left and right and right!=left and right in names and pid not in names[right]:
        j.finding("NAME_OTHER_ID",QUESTION,[pid,*names[right]],refs,
                  "该行的名称精确命中其他目录标识，未命中自身名称。",
                  "核对别名、代表范围和模型归属。",details={"elsewhere":sorted(names[right])})
    for k in ("category","route","form","material","storage"):
        l,r=src.get(k),item.get(k)
        if not l or not r or compact(l)==compact(r):
            continue
        if src.get("vocabulary") and src["vocabulary"]==item.get("vocabulary"):
            j.finding("LABEL_"+k.upper(),QUESTION,[pid],refs,
                      f"相同分类体系内 {k} 字段与目录不同。","核对是否存在有证据的替代使用、工序细分或品牌别名。",
                      details=dict(catalog=l,model=r))
    a,b=_port_tokens(src.get("packaging")),_port_tokens(item.get('packaging'))
    if a and b and a.isdisjoint(b):
        j.finding("PACK_FORM",QUESTION,[pid],refs,
                  "目录与建模资料中辨认出的包装形态没有交集。","区分初级、次级包装、组合件和代表性假设，再核实建模的包装材料。",
                  details=dict(catalog=sorted(a),model=sorted(b)))
    # Process/material evidence with an explicit positive or negative requirement.
    for rule in src.get("requirements",[]):
        if not rule.get('ref') or not rule.get("field") or not rule.get("key"):
            continue
        tokens={compact(t) for t in item.get(rule['field'],[]) if t}
        seen=compact(rule["key"]) in tokens
        if (seen and rule.get("prohibited") is True) or (not seen and rule.get("required") is True):
            j.finding("INPUT_SPECIFICATION",QUESTION,[pid],refs+[rule["ref"]],
                      "明确物料或工序要求与可见清单不一致。","回查汇总过程是否已含该环节，或原料产地、规格和功能的例外。",
                      details=dict(key=rule["key"],observed=seen,field=rule["field"]))
    # Compare only two explicit, same-stage *single item net quantities*.
    if src.get('unit') and src.get('amount') is not None and item.get('per_piece') is True:
        try:
            x=as_unit(item['amount'],item['unit'],src["unit"])
            y=number(src['amount'])
            if not same(x,y,abs_tol=item.get("rounding",1e-9)):
                j.finding("NET_QUANTITY",QUESTION,[pid],refs,
                          "单件净量与原始目录在同量纲内不一致。","检查是否改用了组合装、毛重、代表件或不同版本。",
                          details=dict(as_catalog_unit=x,catalog=y,unit=src['unit']))
        except (Insufficient,KeyError):
            j.finding("NET_BASIS",GAP,[pid],refs,"两处净量缺少可复核的同量纲对应。",
                      "给出质量与体积、套件数量或有效功能之间的换算依据，不能默设密度。")


def check_catalog(j,catalog,items):
    names=defaultdict(list)
    byid=defaultdict(list)
    cases=defaultdict(list)
    for row in catalog:
        byid[row['subject']].append(row)
        names[compact(row.get('name'))].append(row['subject'])
    seen=set()
    for row in items:
        pid=row['subject']
        cases[pid].append(row)
        if pid not in byid:
            j.finding("EXTRA_ID",QUESTION,[pid],[row['ref']],"交付标识没有出现在给定目录。","核对新发现、别名与原始目录的交接关系。")
        elif len(byid[pid])==1:
            _identity(j,byid[pid][0],row,names)
            if row.get("has_model"):
                seen.add(pid)
    for pid,source in byid.items():
        if len(source)>1:
            j.finding("AMBIGUOUS_ID",ERROR,[pid],[s['ref']for s in source],
                      "源目录含相同标识的多个记录。","核对行键与标识的唯一性，保留原始行。")
        if pid not in cases:
            j.finding("MISSING_ROW",GAP,[pid],[s['ref']for s in source],
                      "解析到的交付中没有定位到该原始行。","检查别名、代表覆盖、未交付原因或解析范围。")
    j.metrics.update({"roster_rows":len(catalog),"roster_ids":len(byid),
                      "linked_model_ids":len(seen),"linked_dispositions":len(set(byid)&set(cases))})


def check_balances(j, balances):
    for t in balances:
        refs=[t["ref"]]+[u["ref"] for u in t["flows"] if u.get("ref")]
        ids=t['subjects']
        try:
            if not t.get('complete') or not t.get('scope'):
                raise Insufficient("范围或收支表未封闭")
            if {s['direction'] for s in t['flows']}!={'input','output'}:
                raise Insufficient("未声明输入或输出端")
            parts=defaultdict(list)
            for s in t['flows']:
                if s.get('scope')!=t['scope']:
                    raise Insufficient("平衡双方口径不同")
                q=as_unit(s['amount'],s['unit'],t['unit'])
                if q<0: raise Insufficient("负号表示抵扣、退料或更正，需另行映射")
                parts[s['direction']].append(q)
            x=fsum(parts["input"])
            y=fsum(parts["output"])
            eps=number(t.get("rounding",1e-10))
            if eps<0: raise Insufficient("负容差")
            j.metrics["balances_checked"]+=1
            rec=dict(input=x,output=y,unit=t["unit"],residual=x-y,reference=t["ref"],rounding=eps)
            j.proofs.setdefault('balances',[]).append(rec)
            if not same(x,y,abs_tol=eps):
                j.finding('BALANCE_RESIDUAL',ERROR,ids,refs,
                          "声称封闭的收支在明示单位、范围与精度内不相等。",
                          "检查方向、损耗、存量变化及转换系数，避免人为补差。",details=rec)
            elif t.get("residual_by_definition"):
                j.metrics["defined_residuals"]+=1
        except (KeyError, Insufficient) as exc:
            j.finding("BALANCE_UNKNOWN",GAP,ids,refs,"无法严格检验收支平衡。",
                      "查明平衡范围、量纲和遗漏的端口。",details={"reason":str(exc)[:70]})


def evidence(j, uses, registry):
    for u in uses:
        sid=u['source']
        item=registry.get(sid)
        pid=u['subject']
        if not item:
            j.finding('SOURCE_NOT_FOUND',GAP,[pid],[u["ref"]],"所指来源未在可见索引中唯一找到。",
                      "核对索引键、原件与重新编号的对应关系。",details=dict(source=sid))
            continue
        refs=[item['ref'],u['ref']]
        if item.get("compute") is False and u.get("direct_use"):
            j.finding("SOURCE_RIGHTS",ERROR,[pid],refs,"用途标明直接入算，来源索引明确不允许计算。",
                      "核对授权和实际进入模型的值，保留合法替代和缺口。")
        if not u.get("direct_use"):
            continue
        for k in ('year','site','subject','measure','basis','stage'):
            allowed=item.get('allowed_'+k)
            if allowed and u.get(k) and compact(u[k]) not in {compact(v) for v in allowed}:
                j.finding('EVIDENCE_'+k.upper(),QUESTION,[pid],refs,
                          f"原始来源明示的 {k} 范围未覆盖该项直接使用。",
                          "核对是否为条件代理和是否具有跨对象或时段的外推依据。",
                          details=dict(allowed=allowed,actual=u[k],source=sid))
