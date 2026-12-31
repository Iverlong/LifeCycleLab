"""Discover equivalent graphs and test shared-driver transfers, without matching by score."""
from __future__ import annotations
from collections import defaultdict
from itertools import combinations
import hashlib
import json
import math
from .facts import GAP, QUESTION, Insufficient, compact, number, same, json_bytes


def fingerprint(x):
    return hashlib.sha256(json.dumps(x,sort_keys=True,ensure_ascii=False,
                                    separators=(",",":"),allow_nan=False).encode()).hexdigest()


def group_nodes(n, cf_index):
    """Structural identity by observed coefficients. Ignore the trade name at the reference node.

    Local UUIDs do not assert common process identity. Same structure is not
    sufficient evidence of product equivalence. No scoring or tuning here.
    """
    roots=[j for j,q in enumerate(n["y"]) if q]
    if len(roots)!=1 or n["y"][roots[0]]<=0:raise Insufficient("多需求或负需求")
    flows=[(*[z["flow"][k]for k in ("id","version")],z["direction"],z["unit"],n["c"][cf_index][i])
           for i,z in enumerate(n["inventoryAxes"])]
    memo={}
    def visit(j,active):
        if j in active:raise Insufficient("循环网络仅作数值复算")
        if j in memo:return memo[j]
        upstream=sorted((visit(i,active|{j}),number(row[j])) for i,row in enumerate(n["a"]) if row[j])
        gases=sorted((*flows[i],number(col[j])) for i,col in enumerate(n["b"]) if col[j])
        memo[j]=fingerprint([n["views"][j]["unit"],gases,upstream])
        return memo[j]
    root=roots[0]
    key=fingerprint([visit(root,set()),n["y"][root],n["methodAxes"][cf_index]])
    return key,memo,root


def extract(j,src,cases):
    out={}
    for k,c in cases.items():
        data=j.proofs["native"][k]
        if "value" not in c or "adjoint" not in data:continue
        n=src.json(c["prepared"])["numeric"]
        axis=next(i for i,a in enumerate(n["methodAxes"]) if a["id"]+"@"+a["version"]==c["method"])
        try:
            graph,children,root=group_nodes(n,axis)
        except (Insufficient,RecursionError):
            j.metrics["graph_not_compared"]+=1
            continue
        adj=data["adjoint"]
        names={m["pos"]:m for m in data.get("from_sources",{}).get("nodes",[])}
        leaves={}
        for pos,key in children.items():
            d=adj["direct"][pos]
            x=adj["activity"][pos]
            if pos==root or not x or not names.get(pos,{}).get("name"):continue
            descr=names[pos]
            # A terminal intensity may be perturbed linearly without changing upstream demand.
            if any(row[pos]!=0 for row in n["a"]):continue
            leaves[pos]=dict(name=descr["name"],unit=descr["unit"],identity=key,
                             activity=x,intensity=d,contribution=d*x,ref=descr["ref"])
        # Exclude local identifiers and elemental axis order but preserve activities and every gross dependency.
        operation=[n["a"],n["y"],[s["unit"] for s in n["views"]],n["methodAxes"][axis],
                   [names.get(pos,{}).get("name") for pos in range(len(n["views"])) if pos!=root]]
        out[k]=dict(graph=graph,operation=fingerprint(operation),leaves=leaves,
                    reference=names.get(root),direct=adj["direct"])
    j.proofs["graph_identity"]={k:v["graph"] for k,v in out.items()}
    return out


def duplicate_groups(j,base,details,catalog,scope):
    groups=defaultdict(list)
    for key,c in base.items():
        if key in details: groups[details[key]["graph"]].append(c)
    examples=[]
    for fp,members in sorted(groups.items()):
        if len({v["subject"] for v in members})<2:continue
        refs=[]
        for c in members:
            pid=c["subject"]
            refs.extend([c["ref"],c["prepared"]+"#numeric",catalog[pid]["ref"]])
            if pid in scope:refs.append(scope[pid]["ref"])
        variants=sorted({scope.get(x["subject"],{}).get("route") or "" for x in members})
        examples.append(dict(ids=[c["subject"] for c in members],sha256=fp,ref=refs,route_codes=variants,
                             demand=members[0].get("demand"),basis=members[0].get("basis"),result=members[0]["value"]))
    j.proofs["coincident_models"]=examples
    j.metrics["identical_graph_groups"]=len(examples)
    if examples:
        j.finding("SAME_GRAPH",QUESTION,[p for r in examples for p in r["ids"]],[x for r in examples for x in r["ref"]],
                  f"不同目录标识形成 {len(examples)} 组相同的数值网络。递归比较参考量、单位、上游用量、基本流及表征，剔除当地编号和商品名。",
                  "回查同一过程能否代表各自的配方、工艺和初级包装。若有可分辨的差异证据，请追到实际输入；若只能共用代理，请界定可报告的共同部分。相同网络本身不构成错误。",
                  details=[{k:v for k,v in r.items() if k!="ref"} for r in examples])


def transfer(j,cases,base,details,comparison):
    """Only perturb a proven one-column change; do not transplant a bundled route.

    All potential consumers must have the identical observed versioned elementary
    vector, name, unit and intensities at a terminal port. That is an explicit
    hypothetical set, not a claim that the producer tied their parameters.
    """
    by_id={x["subject"]:k for k,x in base.items()}
    templates=defaultdict(list)
    for key in base:
        if key not in details:continue
        for z in details[key]["leaves"].values():
            templates[(z["name"],z["unit"],z["identity"])].append((key,z))
    shared=[]
    for (name,unit,key),entries in templates.items():
        ids=sorted({base[k]["subject"] for k,_ in entries})
        if len(ids)>1:
            shares=[abs(t["contribution"]/base[k]["value"]) for k,t in entries if base[k]["value"]]
            shared.append(dict(name=name,unit=unit,structural_id=key,subjects=ids,
                               largest_abs_share=max(shares,default=None),sources=[v["ref"] for _,v in entries]))
    j.proofs["potential_sharing"]=shared
    j.metrics["repeated_terminal_profiles"]=len(shared)
    proposed=[]
    for key,alt in cases.items():
        if key in base or key not in details:continue
        original=by_id.get(alt["subject"])
        if original not in details:continue
        d,e=details[original],details[key]
        if d["operation"]!=e["operation"]:continue
        a,b=d["direct"],e["direct"]
        changed=[pos for pos,(x,y) in enumerate(zip(a,b)) if not same(x,y)]
        if len(changed)!=1 or len(a)!=len(b):continue
        idx=changed[0]
        if idx not in d["leaves"] or idx not in e["leaves"]:continue
        leaf,other=d["leaves"][idx],e["leaves"][idx]
        if leaf["name"]!=other["name"] or leaf["unit"]!=other["unit"]:continue
        coefficient=other["intensity"]-leaf["intensity"]
        origin=base[original]
        if not same(origin["value"]+coefficient*leaf["activity"],alt["value"]):continue
        entries=templates[(leaf["name"],leaf["unit"],leaf["identity"])]
        by_item=defaultdict(list)
        for k,z in entries:by_item[k].append(z)
        if len(by_item)<2 or len(by_item[original])!=1:continue
        scenario=[]
        for k,parts in sorted(by_item.items()):
            c=base[k]
            q=math.fsum(z["activity"] for z in parts)
            delta=coefficient*q
            scenario.append(dict(subject=c["subject"],key=k,basis=c["basis"],derivative=q,delta=delta,
                                prior=c["value"],alternative=c["value"]+delta,refs=[z["ref"] for z in parts]))
        opposite=[]
        for z,w in combinations(scenario,2):
            p,q=[comparison.get(v["subject"]) for v in (z,w)]
            if not p or p!=q:continue
            r=z["prior"]-w["prior"]
            s=z["alternative"]-w["alternative"]
            if min(r,s)<-1.e-9 and max(r,s)>1.e-9:
                opposite.append(dict(pair=[z["subject"],w["subject"]],before=r,after=s))
        proposed.append(dict(observed_cases=[original,key],driver=leaf["name"],unit=leaf["unit"],
                             change=[leaf["intensity"],other["intensity"]],observed_refs=[leaf["ref"],other["ref"],alt["ref"]],
                             predictions=scenario,opposite=opposite))
    j.proofs['transfer']=proposed
    j.metrics["shared_counterfactuals"]=len(proposed)
    for rec in proposed:
        rows=rec["predictions"]
        order=sorted((t for t in rows if t['prior']),key=lambda t:-abs(t['delta']/t['prior']))
        small=[{k:v for k,v in t.items() if k not in ("key","refs")}for t in order[:3]]
        j.finding("SHARED_CHANGE",QUESTION,[t["subject"] for t in rows],
                  [*rec["observed_refs"],*[r for z in rows for r in z["refs"]]],
                  f"交付两种工况之间仅一个末端过程强度改变，可由原活动量精确回代。若对同名、同单位和同基本流向量的重复项同步切换，涉及 {len(rows)} 个对象。",
                  "核对这些实例是否共享来源和条件。已做联动时请核实落地范围，非共享者应保留例外依据。下列为条件推演，不能作为其他对象的实测或必然变更。只按相对影响列示样例。",
                  details=dict(driver=rec["driver"],denominator=rec["unit"],change=rec["change"],samples=small,
                               reversals=rec["opposite"][:2],anchor=rec["observed_cases"]))


def trace_profiles(j,src,cases,base,catalog,scope,comparison):
    details=extract(j,src,cases)
    duplicate_groups(j,{k:v for k,v in base.items() if v["subject"] in catalog},details,catalog,scope)
    transfer(j,cases,base,details,comparison)
    return details
