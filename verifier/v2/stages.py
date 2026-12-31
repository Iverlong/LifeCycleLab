"""Recover candidate stages from observed interventions, never from product names.

The limited inverse problem here is intentionally falsifiable. If several
processes fit in different stages, no stage is assigned. A match can result
from shared design assumptions, not independent evidence.
"""
from __future__ import annotations
from collections import defaultdict, Counter
from itertools import combinations
from math import fsum
from ..facts import same, number, QUESTION
from ..tables import mapped
from ..robustness import canonical
from .screen import partition


def identifying_patterns(deltas,exposure):
    """Fit delta_i = beta * activity_i and reject ambiguous cross-stage fits."""
    accepted=[]
    if len(deltas)<3 or len({round(abs(d),12) for d in deltas.values()})<2:return accepted
    for key,quantity in sorted(exposure.items()):
        entries=[(quantity.get(p,0.),d)for p,d in sorted(deltas.items())]
        values=[x for x,d in entries if abs(x)>1e-14 and abs(d)>1e-12]
        if len(values)<3 or same(min(values),max(values)):continue
        den=fsum(x*x for x,d in entries)
        beta=fsum(x*d for x,d in entries)/den
        if all(same(x*beta,d,abs_tol=1e-11,rel_tol=1e-7) for x,d in entries):
            accepted.append(dict(stage=key[0],driver=key[1],unit=key[2],beta=beta,n=len(values)))
    return accepted


def leader(stages):
    order=sorted(stages,key=lambda k:(-stages[k],k))
    if len(order)<2 or same(stages[order[0]],stages[order[1]]):return None
    return order[0] if stages[order[0]]>0 else None


def crossing(base,terms):
    """Try every distinct, localized control pair. Revoke one at a time."""
    best=leader(base)
    if not best:return 0,[]
    count=0
    results=[]
    for a,b in combinations(terms,2):
        if a["knob"]==b["knob"] or a["stage"]==b["stage"]:continue
        if not (a["stage"] in base and b["stage"]in base):continue
        if any(base[v["stage"]]+v["delta"]<0 for v in (a,b)):continue
        def apply(rows):
            x=base.copy()
            for v in rows:x[v["stage"]]+=v["delta"]
            return x
        l,r,joint=apply([a]),apply([b]),apply([a,b])
        count+=1
        after=leader(joint)
        if not after or after==best:continue
        margin=joint[after]-joint[best]
        scale=max(1e-12,sum(abs(x)for x in base.values()))
        results.append(dict(before=best,after=after,margin=margin,relative_margin=margin/scale,
                            singles=[leader(l),leader(r)],only_joint=leader(l)==leader(r)==best,
                            old_levels={k:base[k]for k in (best,after)},
                            single_levels=[{k:x[k]for k in (best,after)} for x in (l,r)],
                            new_levels={k:joint[k]for k in (best,after)},terms=[a,b]))
    return count,results


def group_data(j,src,cfg):
    grouped=defaultdict(list)
    for r in mapped(src,cfg["processes"]):
        grouped[r["subject"],r["scenario"]].append(r)
    exposure=defaultdict(dict)
    levels={}
    for key,case in j.proofs["cases"].items():
        if "value" not in case:continue
        native=j.proofs["native"].get(key,{})
        if any(t["code"].startswith("NATIVE_") and case["prepared"]in t["references"]for t in j.findings):continue
        if native.get("issues") or native.get("from_sources",{}).get("deltas"):continue
        nodes={tuple(t["process"]):t for t in native.get("from_sources",{}).get("nodes",[])}
        rows=grouped[case["subject"],case["scenario"]]
        if not rows or len(nodes)!=len(rows) or set(nodes)!={(r["id"],r["version"])for r in rows}:continue
        if not all(r.get("stage") and r.get("unit") and r.get("key") and
                   r["unit"]==nodes[r["id"],r["version"]]["unit"] and
                   "contributions" in nodes[r["id"],r["version"]] for r in rows):continue
        sums=defaultdict(float)
        for r in rows:sums[r["stage"]]+=nodes[r["id"],r["version"]]["contributions"]
        if not same(fsum(sums.values()),case["value"]):continue
        levels[key]=dict(sums)
        if case["scenario"]!=cfg["base"]:continue
        for r in rows:
            signature=r["stage"],r["key"],r["unit"]
            exposure[signature][case["subject"]]=nodes[r["id"],r["version"]]["activity"]
    return levels,exposure


def run(j,src,cfg):
    if not cfg.get("base") or not cfg.get("processes") or not cfg.get("sensitivity"):return
    totals,exposure=group_data(j,src,cfg)
    cases=j.proofs["cases"]
    base={x["subject"]:x for key,x in cases.items()if x["scenario"]==cfg["base"]and key in totals}
    signatures=j.proofs.get("graph_identity",{})
    trials=j.proofs.get("sensitivity",{}).get("observations",{})
    singles={k:partition(rows)[0]for k,rows in trials.items() if k in base}
    variants=defaultdict(list)
    for key,c in cases.items():
        if key in totals and c["scenario"]!=cfg["base"] and c.get("parameters"):
            variants[c["subject"],canonical(c["parameters"])].append(c)
    effects=defaultdict(dict)
    for pid,rows in singles.items():
        for setting,r in rows.items():
            effects[setting][pid]=r["delta"]
    proofs={}
    terms=defaultdict(list)
    trigger=[]
    checked=0
    for setting,deltas in sorted(effects.items()):
        ids={signatures[base[k]["key"]]for k,d in deltas.items()if not same(d,0) and base[k]["key"]in signatures}
        fits=identifying_patterns(deltas,exposure) if len(ids)>=3 else []
        stages={f["stage"] for f in fits}
        proof=dict(fits=fits,distinct_numerical_graphs=len(ids),calibration=[],discarded=[])
        # Reject a transferable localization if checked one-factor variants
        # contradict it. A native mismatch cannot be filled by an inverse fit.
        direct={}
        for pid,d in deltas.items():
            matches=variants.get((pid,setting),[])
            if not matches:continue
            if len(matches)!=1 or not same(matches[0]["value"]-base[pid]["value"],d):
                proof["discarded"].append(pid)
                continue
            original=totals[base[pid]["key"]]
            after=totals[matches[0]["key"]]
            changed={s for s in original.keys()|after.keys() if not same(original.get(s,0),after.get(s,0))}
            if len(changed)!=1 or not changed.issubset(original):
                proof["discarded"].append(pid)
                continue
            direct[pid]=next(iter(changed))
            proof["calibration"].append(dict(subject=pid,stage=direct[pid],ref=matches[0]["ref"]))
        if proof["discarded"] or set(direct.values())-stages:stages=set()
        proofs[setting]=proof
        for pid,d in deltas.items():
            if same(d,0):continue
            stage=direct.get(pid)or (next(iter(stages)) if len(stages)==1 and pid not in proof["discarded"]else None)
            if not stage:continue
            r=singles[pid][setting]
            terms[pid].append(dict(knob=r["knob"],stage=stage,delta=d,setting=setting,ref=r["ref"],
                support="native_delta" if pid in direct else "conditional_activity_fit"))
    for pid,items in sorted(terms.items()):
        key=base[pid]["key"]
        n,samples=crossing(totals[key],items)
        checked+=n
        for x in samples:
            combination={}
            import json
            for term in x["terms"]:combination.update(json.loads(term["setting"]))
            full=canonical(combination)
            x.update(subject=pid,baseline=base[pid]["ref"],basis=base[pid]["basis"],unit=base[pid]["impact_unit"])
            # If a joint result exists, do not report an additive surrogate as an unobserved trial.
            known=[r for r in trials.get(pid,[]) if canonical(r["setting"])==full]
            if variants.get((pid,full)) or known:continue
            trigger.append(x)
    trigger.sort(key=lambda t:(-int(t["only_joint"]),-t["relative_margin"],t["subject"]))
    j.proofs["stage_frontier"]=dict(evidence=proofs,terms=dict(terms),cases=trigger,levels=totals)
    j.metrics["localized_one_factor_changes"]=sum(map(len,terms.values()))
    j.metrics["joint_stage_tests"]=checked
    j.metrics["joint_stage_switches"]=len(trigger)
    j.metrics["stage_only_joint"]=sum(t["only_joint"]for t in trigger)
    unique=[x for x in trigger if x["only_joint"]]
    if not unique:return
    top=unique[0]
    j.finding("STAGE_FRONTIER",QUESTION,[t["subject"]for t in unique],
        [q for x in unique for q in [x["baseline"],*[v["ref"]for v in x["terms"]]]],
        f"分别改变两项时最大已计阶段都不变。若各自效应定位成立且没有交互，合并后 {len(unique)} 组设置的首位阶段会改变。",
        "先核对两项参数能否共存、单位和作用位置，再同时改变并重解，分别撤掉其中一项。标为 conditional_activity_fit 的效应只与多组活动量成比例，不能由此认定因果。margin 是新旧两阶段差，反向交互达到它即可抵消换向。",
        details=dict(example=top,total_pairs=checked,meaning="针对同一参考量，不跨对象合计。只计已接入的阶段。"))
