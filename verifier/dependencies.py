"""Named one-factor tests, finite removal priorities and conditional common-factor inference."""
from __future__ import annotations
from collections import defaultdict
import json
from math import fsum
from .facts import Insufficient, same, number, QUESTION
from .coupling import analyze_joint


def rank_by_removal(j):
    """If one knob were fixed to its base value, how much tested spread would disappear?"""
    reductions=j.proofs.get("sensitivity",{}).get("remove",{})
    priority=[]
    for pid,data in sorted(reductions.items()):
        if not data.get("largest"): continue
        values=data["remove"]
        span=data["envelope_width"]
        peak=data["largest"]
        if not span or not values:continue
        top=max(sorted(values),key=lambda k:values[k]["shrinkage"])
        score=values[top]["shrinkage"]/span
        priority.append(dict(subject=pid,group=top,span_reduction_pct=round(100*score,3),
                             peak=peak["knob"],peak_delta_pct=round(peak["relative_pct"],3)
                             if peak["relative_pct"] is not None else None,ref=peak["ref"]))
    priority.sort(key=lambda x:(-x["span_reduction_pct"],x["subject"]))
    j.proofs['priority']=priority
    return priority


def tight_bounds(samples):
    """Conservative diagnostic for a scalar intensity shared across equal physical leaf profiles."""
    constraints=[]
    for rec in samples:
        q=number(rec['activity'])
        if q<=0:raise Insufficient("活动量须为正")
        delta=number(rec["value"])-number(rec["prior"])
        eps=max(1.e-10,abs(rec["prior"])*1.e-8,abs(rec["value"])*1.e-8)
        implied=rec["original"]+delta/q
        rec.update(implied=implied,allowed=(implied-eps/q,implied+eps/q))
        constraints.append(rec["allowed"])
    return max(x[0] for x in constraints),min(x[1] for x in constraints)


def shared_parameter_tests(j,cases):
    """Screen only identified single-cell native shifts with numeric scalar overrides.

    The test hypothesis is intentionally narrow. A disagreement can be a legitimate
    recipe change or an inapplicable parameter, never by itself a proven error.
    """
    observations=j.proofs.get("sensitivity",{}).get("observations",{})
    trace=[]
    blocks=[]
    block_rows=[]
    for transfer in j.proofs.get("transfer",[]):
        before,after=[cases[k] for k in transfer["observed_cases"]]
        choices=after.get("parameters")
        if not choices:continue
        params=json.loads(choices)
        if not isinstance(params,dict) or len(params)!=1:continue
        name,actual=next(iter(params.items()))
        original,replacement=transfer["change"]
        if type(actual) not in (int,float) or not same(actual,replacement) or original<0:continue
        subjects={p["subject"]:p for p in transfer["predictions"] if p["derivative"]>0}
        groups=defaultdict(list)
        for pid,p in subjects.items():
            for obs in observations.get(pid,[]):
                setting=json.loads(obs["setting"])
                if set(setting)!={name} or type(setting[name]) not in (float,int) or setting[name]<0:continue
                q=p["derivative"]
                y=p["prior"]+q*(setting[name]-original)
                groups[setting[name]].append(dict(subject=pid,activity=q,prior=p["prior"],value=obs["value"],
                       ref=obs["ref"],original=original,expected=y,delta=obs["value"]-y,model_ref=p["refs"]))
        for value,samples in sorted(groups.items()):
            lo,hi=tight_bounds(samples)
            distinct=sorted({x["subject"] for x in samples})
            hit=lo<=value<=hi
            rec=dict(parameter=name,tested_value=value,identity=transfer["driver"],unit=transfer["unit"],source=transfer["observed_refs"],
                     overlap=[lo,hi] if lo<=hi else None,compatible=hit,samples=samples)
            trace.append(rec)
            j.metrics["conditional_replays"]+=len(samples)
            if len(distinct)>1:
                # Use common intensities in numerical coordinates, not mass. LCA axes have
                # already been checked above. The LP is dimensionless (ratio to one stated unit).
                bound=max(1.,original,value,*(abs(a) for t in samples for a in t["allowed"]))
                block_id="shared:"+name+"="+str(value)+":"+transfer["driver"]
                constraints=[dict(ref=t["ref"],complete=True,scope=block_id,unit="1",min=t["allowed"][0],
                                  max=t["allowed"][1],coeff={"intensity_ratio":1.}) for t in samples]
                blocks.append(dict(scope=block_id,ref=after["ref"],subjects=distinct,unit="1",
                    variables={"intensity_ratio":dict(min=0.,max=bound,unit="1",scope=block_id)},constraints=constraints))
                block_rows.append(rec)
            if not hit:
                bad=[t for t in samples if not t["allowed"][0]<=value<=t["allowed"][1]]
                j.finding("SCALAR_INFERENCE",QUESTION,distinct,[before["ref"],after["ref"],*[x["ref"] for x in samples]],
                          "把单一强度设置同步用于重复末端过程时，部分已报测试不满足相同线性关系。",
                          "确认参数是否为同单位的过程强度，是否还改变工艺、成分、用量或作用域。此检验以相同语义和固定活动量为前提。",
                          details=dict(parameter=name,value=value,examples=bad[:3]))
    j.proofs["linked_scenarios"]=trace
    if blocks:
        from .facts import Journal
        temp=Journal()
        analyze_joint(temp,blocks)
        j.metrics["joint_parameter_systems"]=temp.metrics["joint_checked"]
        j.metrics["joint_parameter_constraints"]=sum(len(b["constraints"])for b in blocks)
        j.metrics["joint_parameter_ablation"]=sum(len(z["ablation"])for z in temp.proofs["joint"])
        j.proofs["parameter_lp"]=temp.proofs["joint"]
        j.proofs["parameter_solver_notes"]=temp.findings
        # The direct interval proof above is tighter than solver tolerances. Preserve conflicts as unknown.
        if len(temp.proofs["joint"])!=len(blocks):
            j.finding("PARAMETER_NUMERICS","unknown",[p for b in blocks for p in b["subjects"]],
                      [b["ref"] for b in blocks],"部分条件约束无法取得可靠的数值解。","保留解析区间并核对病态缩放。")
        else:
            for item,proof in zip(block_rows,temp.proofs["joint"]):
                if bool(item["overlap"])!=bool(proof["proof"]["feasible"]):
                    j.finding("PARAMETER_PRECISION","unknown",[z["subject"]for z in item["samples"]],
                              [z["ref"]for z in item["samples"]],"联合求解与严格浮点区间交集结论不同。",
                              "按原始有效精度重核限制，保留不可判定。")
