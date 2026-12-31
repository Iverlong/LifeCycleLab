"""Conditional paired factorial diagnostics, limited to matched, reported interventions."""
from __future__ import annotations
from collections import defaultdict, Counter
from itertools import combinations
import json
from ..facts import same, number, QUESTION
from ..robustness import canonical


def partition(rows):
    # Avoid conflating branch labels and avoid cherry-picking when a setting repeats.
    raw=defaultdict(list)
    for x in rows:
        key=canonical(x["setting"])
        raw[key].append(x)
    singles={}
    pairs={}
    ambiguous=set()
    for key,items in raw.items():
        fields=json.loads(key)
        if len(items)!=1:
            ambiguous.add(key)
            continue
        if any(isinstance(v,(list,dict)) or v is None for v in fields.values()):continue
        if len(fields)==1:singles[key]=items[0]
        if len(fields)==2:pairs[key]=items[0]
    return singles,pairs,ambiguous


def sign(x,scale):
    eps=max(1e-10,1e-8*abs(scale))
    return 0 if abs(x)<=eps else 1 if x>0 else -1


def matched_pair(a,b,base1,base2,obs1,obs2):
    """Return all two-knob counterexamples and count every eligible trial pair."""
    s,t,z=partition(obs1)
    w,h,y=partition(obs2)
    n=0
    same_source=0
    bad=0
    conflicts=0
    d=base1-base2
    scale=max(abs(base1),abs(base2))
    before=sign(d,scale)
    results=[]
    for left,right in combinations(sorted(set(s)&set(w)),2):
        u,v=json.loads(left),json.loads(right)
        if u.keys() & v.keys():continue
        full=canonical({**u,**v})
        if full in z or full in y:
            bad+=1
            continue
        n+=1
        dl=s[left]["value"]-w[left]["value"]
        dr=s[right]["value"]-w[right]["value"]
        predicted=dl+dr-d
        actual=None
        refs=[s[left]['ref'],w[left]['ref'],s[right]['ref'],w[right]['ref']]
        if full in t and full in h:
            actual=t[full]["value"]-h[full]["value"]
            same_source+=1
            refs.extend([t[full]["ref"],h[full]["ref"]])
            if sign(actual,scale)!=sign(predicted,scale):conflicts+=1
        elif full in t or full in h:
            bad+=1
            continue
        if not before or before!=sign(dl,scale) or before!=sign(dr,scale):continue
        target=actual if actual is not None else predicted
        if sign(target,scale)!=-before:continue
        results.append(dict(pair=[a,b],changes=json.loads(full),before=d,singles=[dl,dr],
            additive=predicted,observed=actual,interaction_to_tie=-predicted,
            relative_margin=abs(target)/max(scale,1e-10),refs=refs))
    return dict(combinations=n,observed=same_source,ambiguous=bad,conflicts=conflicts,opposed=results)


def run(j,cfg):
    if not cfg.get("base"):return
    eligible=j.proofs.get("ambit",{}).get("comparison_criteria",{})
    cases={v["subject"]:v for v in j.proofs['cases'].values() if v["scenario"]==cfg["base"] and "value"in v}
    obs=j.proofs.get("sensitivity",{}).get("observations",{})
    groups=defaultdict(list)
    for k in sorted(set(eligible)&set(cases)&set(obs)):
        case=cases[k]
        if case.get("basis") and case.get("impact_unit") and case.get("demand",0)>0:
            groups[tuple(eligible[k])+(case["method"],case["impact_unit"],case["demand"])].append(k)
    total=Counter()
    records=[]
    for key,ids in groups.items():
        for a,b in combinations(ids,2):
            data=matched_pair(a,b,cases[a]["value"],cases[b]["value"],obs[a],obs[b])
            if not data['combinations']and not data['ambiguous']:continue
            for item in data["opposed"]:
                item.update(basis=key[1],unit=key[3],base_refs=[cases[a]["ref"],cases[b]["ref"]])
            total.update({k:v for k,v in data.items() if k!="opposed"})
            records.append(dict(pair=[a,b],basis=key[1],family=key[0],**data))
    j.proofs["factorial_pairs"]=records
    j.metrics["paired_subjects_tested"]=len(records)
    for k,v in total.items():j.metrics["paired_factorial_"+k]=v
    potential=[x for r in records for x in r["opposed"]]
    j.metrics["only_joint_directions"]=len(potential)
    for obs_key in (True,False):
        hits=[q for q in potential if (q["observed"] is not None)==obs_key]
        if not hits:continue
        hits.sort(key=lambda t:(-t["relative_margin"],t['pair'],canonical(t["changes"])))
        sample=hits[0]
        count=len({tuple(t['pair'])for t in hits})
        fact=("联合试算表中的差额换向" if obs_key else "在两项单因素效应相加且交互项为零的假设下，预测差额换向")
        j.finding("JOINT_OBSERVED" if obs_key else "JOINT_SCREEN",QUESTION,
            [s for q in hits for s in q["pair"]],[r for x in hits for r in x["base_refs"]+x["refs"]],
            f"同类同参考量的 {count} 对对象在分别改变两个参数时均保持原差额方向，{fact}。",
            "先核对两对象的功能、基准、共用前提与工况是否相容。示例差额按前者减后者计算。interaction_to_tie 是使加性预测相等所需的有符号交互差。联合复算前不可据此排序或主张变化。",
            details={"example":sample,"pairs":count,"states":len(hits),"tested":total["combinations"]})
