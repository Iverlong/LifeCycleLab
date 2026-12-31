"""Cross-product propagation using *only* explicitly observed alternatives.

Never multiply independent minima into a joint scenario. Do not use the number of
catalogue entries, capacity or purchases as a weighting rule for enterprise PCF.
"""
from __future__ import annotations
from collections import defaultdict
from itertools import combinations
import json
import math
from .facts import QUESTION, GAP, Insufficient, same, number, json_bytes
from .tables import mapped
from .stress import explicit_reversals


def canonical(raw):
    obj=json_bytes(raw.encode()) if isinstance(raw,str) else raw
    if not isinstance(obj,dict):raise Insufficient("情景改动不是键值对象")
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False)


def independent_delta(rows, product, base, r, knob):
    reported=number(r["value"])
    x=number(base["value"])
    refs=[r["ref"],base["ref"]]
    rows.eq("SENSITIVITY_DELTA",r,refs,r.get("change"),r.get("delta"),reported-x)
    if x and "pct" in r:rows.eq("SENSITIVITY_PERCENT",r,refs,r.get("change"),r.get("pct"),100*(reported-x)/x)
    return dict(knob=knob,display=r.get("change"),value=reported,delta=reported-x,ref=r["ref"],
                relative_pct=(reported-x)/abs(x)*100 if x else None)


def reduction(deltas):
    """Size and critical assumptions of a finite one-at-a-time envelope, including baseline."""
    ordered=sorted(deltas,key=lambda r:(-abs(r["delta"]),r["ref"]))
    def width(sub):
        vals=[0.,*[z["delta"]for z in sub]]
        return max(vals)-min(vals)
    span=width(ordered)
    removals={}
    for key in sorted({t["knob"] for t in ordered}):
        rest=[t for t in ordered if t["knob"]!=key]
        removals[key]=dict(width_without=width(rest),shrinkage=span-width(rest),
                           remaining_max_abs=abs(rest[0]["delta"]) if rest else 0.)
    return dict(largest=ordered[0] if ordered else None,envelope_width=span,remove=removals)


def shared_endpoints(data):
    """Which individual extreme choices cannot be made at a single common setting?"""
    # members -> {state -> (absolute value, source ref)}. Intersect available states.
    ids=sorted(data)
    common=set.intersection(*(set(data[p]) for p in ids)) if ids else set()
    if len(ids)<2 or len(common)<2:return None
    states=sorted(common)
    vals={p:[number(data[p][s][0]) for s in states] for p in ids}
    high={p:{s for s,z in zip(states,v) if same(z,max(v))} for p,v in vals.items()}
    low={p:{s for s,z in zip(states,v) if same(z,min(v))} for p,v in vals.items()}
    def witness(ends):
        feasible=set(states)
        for p in ids:feasible&=ends[p]
        if feasible:return dict(feasible=True,states=sorted(feasible))
        subset=ids[:]
        for p in ids:
            trial=[v for v in subset if v!=p]
            if trial and not set.intersection(*(ends[v] for v in trial)):subset=trial
        proof={p:dict(values=vals[p],at=sorted(ends[p]),refs=[data[p][s][1] for s in states]) for p in subset}
        return dict(feasible=False,irreducible_witness=proof)
    return dict(members=ids,states=states,upper=witness(high),lower=witness(low))


def examine(j,src,cfg,cases,base,products,comparison,rows):
    if not cfg.get("sensitivity"):return
    anchor={r["subject"]:r for r in base.values()}
    alternates=defaultdict(list)
    for k,v in cases.items():
        if k in base or not v.get("parameters"):continue
        alternates[v["subject"],canonical(v["parameters"])].append(v)
    seen=defaultdict(list)
    checks=defaultdict(list)
    by_pid=defaultdict(list)
    groups=defaultdict(lambda:defaultdict(dict))
    matched=[]
    for r in mapped(src,cfg["sensitivity"]):
        j.metrics["sensitivity_rows"]+=1
        pid=r["subject"]
        b=anchor.get(pid)
        if not b or b["scenario"]!=r.get("scenario") or b.get("value") is None:
            rows.flag("SENSITIVITY_ANCHOR",r,[r["ref"]],"scenario",r.get("scenario"),None,GAP)
            continue
        setting=canonical(r["overrides"])
        fields=json.loads(setting)
        control="+".join(sorted(fields))
        result=independent_delta(rows,pid,b,r,control)
        result["setting"]=setting
        by_pid[pid].append(result)
        seen[pid,setting].append(result)
        exact=alternates[pid,setting]
        if len(exact)==1 and "value" in exact[0]:
            j.metrics["sensitivity_native_pairs"]+=1
            actual=exact[0]
            rows.eq("SENSITIVITY_VS_NATIVE",r,[r["ref"],actual["ref"]],"reported",result["value"],actual["value"])
            matched.append(dict(ref=r["ref"],case=actual["key"],delta=result["value"]-actual["value"]))
        # One knob only. A base row with a local implicit default is not a known common value.
        if len(fields)==1 and pid in comparison:
            family,unit=comparison[pid]
            bucket=groups[control,family,unit][pid]
            bucket[setting]=(result["value"],result["ref"]) if setting not in bucket else None
    for (pid,setting),repeated in seen.items():
        if len(repeated)>1 and not all(same(x['value'],repeated[0]['value']) for x in repeated):
            rows.flag("SCENARIO_COLLISION",anchor[pid],[t["ref"]for t in repeated],setting,
                      [t["value"]for t in repeated],None,QUESTION)
    reductions={}
    for pid,vals in by_pid.items():
        r=products.get(pid)
        report=reduction(vals)
        reductions[pid]=report
        j.metrics["leave_group_out_tests"]+=len(report["remove"])
        if r and r.get("driver") and r.get("delta") is not None:
            best=report["largest"]
            ties=[x for x in vals if same(abs(x["delta"]),abs(best["delta"]))]
            if not any(x["display"]==r["driver"] and same(x["delta"],r["delta"]) for x in ties):
                rows.flag("MAXIMUM_IN_TABLE",anchor[pid],[r["ref"],best["ref"]],"top change",
                          [r["driver"],r["delta"]],[best["display"],best["delta"]],QUESTION)
    j.proofs["sensitivity"]=dict(native_pairs=matched,remove=reductions,observations=dict(by_pid))
    # A conditional finite feasibility test; no weights, no fictional joint product portfolio.
    proofs=[]
    incompatible=[]
    points=[]
    for (control,family,unit),group in sorted(groups.items()):
        if len(group)<2:continue
        clean={k:{s:t for s,t in vals.items() if t} for k,vals in group.items()}
        for pid,bins in clean.items():
            for s,(value,ref) in bins.items():
                points.append(dict(subject=pid,value=value,ref=ref,scenario=s,basis=unit,
                                   family=family,comparable=True))
        result=shared_endpoints(clean)
        if result:
            result.update(knob=control,family=family,basis=unit)
            proofs.append(result)
            for direction in ("lower","upper"):
                if not result[direction]["feasible"]:
                    incompatible.append((result,direction))
    explicit_reversals(j,points)
    j.proofs["common_setting_tests"]=proofs
    j.metrics["joint_setting_groups"]=len(proofs)
    j.metrics["incompatible_endpoints"]=len(incompatible)
    if incompatible:
        pairs=[p[d]["irreducible_witness"]for p,d in incompatible]
        p,d=incompatible[0]
        j.finding("CONDITIONAL_ENDPOINTS",QUESTION,[pid for z in pairs for pid in z],
                  [ref for z in pairs for t in z.values()for ref in t["refs"]],
                  f"同一数值或类别设置要求下，有 {len(incompatible)} 组单项上缘或下缘无法同时出现。仅检验同名参数且同时已报的离散取值。",
                  "先核实参数是否跨对象共用，再决定单项端点能否并列。各自独立的厂址或配方可以不同，不能据此认定总账错误。",
                  details=dict(knob=p["knob"],basis=p["basis"],states=p["states"],direction=d,witness=p[d]["irreducible_witness"]))
    j.metrics["sensitivity_without_native_pair"]=j.metrics["sensitivity_rows"]-len(matched)
    if j.metrics["sensitivity_without_native_pair"] and reductions:
        rank=sorted((z['largest'] for z in reductions.values() if z["largest"] and z["largest"]["relative_pct"] is not None),
                    key=lambda x:-abs(x["relative_pct"]))
        paired={x["ref"] for x in matched}
        top=[x for x in rank if x["ref"] not in paired]
        if top:
            j.finding("UNMATCHED_SCENARIO",GAP,[pid for pid,r in reductions.items() if r["largest"] in top],
                      [x["ref"]for x in top],
                      "部分对象的最大单项变化缺少同对象、同参数组合的独立原生配对。已校验增量运算，不能仅凭增量确认过程如何改变。",
                      "可从下列大影响假设回查参数来源、单位、实际落地和共同适用范围。已有其他可审计推导也可说明。未要求为每项生成文件。",
                      details=dict(unmatched_rows=j.metrics["sensitivity_without_native_pair"],examples=top[:3]))
