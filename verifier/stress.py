"""Targeted stress tests. No probability assumptions or expected answers.

Affine changes of an observed factor are determined by the physical amount of
that factor. Do not treat two equal names or printed values as a shared node.
"""
from __future__ import annotations
from collections import defaultdict
from itertools import combinations
from math import fsum
import numpy as np
from .facts import number, Insufficient, same, ERROR, GAP, QUESTION


def adjoint(pre, method):
    """Calculate sensitivity to any foreground coefficient. Indices are zero based."""
    n=pre["numeric"]
    a,b,c,y=(np.asarray(n[k],dtype=float) for k in ("a","b","c","y"))
    ids=[d["id"]+"@"+d["version"] for d in n["methodAxes"]]
    if ids.count(method)!=1 or len(y)>850:
        raise Insufficient("无唯一目标轴或超出稠密求解上限")
    direct=c[ids.index(method)] @ b
    matrix=np.eye(len(y))-a
    x=np.linalg.solve(matrix,y)
    adj=np.linalg.solve(matrix.T,direct)
    total=float(direct @ x)
    if not same(total,adj @ y):
        raise Insufficient("原解与对偶重构不符")
    links=[]
    for i,j in zip(*np.nonzero(a)):
        # A relative change is local elasticity; it need not be a finite effect in cycles.
        links.append(dict(row=int(i),column=int(j),value=float(a[i,j]),derivative=float(adj[i]*x[j]),
                          local=float(adj[i]*x[j]*a[i,j])))
    return dict(total=total,activity=x.tolist(),direct=direct.tolist(),intensity=adj.tolist(),
                nonadditive_links=sorted(links,key=lambda x:-abs(x["local"])),
                contributions=(x*direct).tolist())


def explicit_reversals(journal, points):
    """Search the actual jointly named states. No free parameter combinations."""
    by_group=defaultdict(lambda: defaultdict(dict))
    for x in points:
        if not x.get("family") or not x.get("basis") or not x.get("scenario") or x.get("comparable") is not True:
            journal.metrics["state_rows_unpaired"]+=1
            continue
        key=(x["family"],x["basis"])
        d=by_group[key][x["subject"]]
        name=x["scenario"]
        d[name]=x if name not in d else None
    result=[]
    for key,rows in sorted(by_group.items()):
        flips=[]
        for a,b in combinations(sorted(rows),2):
            comparisons=[]
            for state in sorted(rows[a].keys() & rows[b].keys()):
                left,right=rows[a][state],rows[b][state]
                if not left or not right:continue
                dif=number(left["value"])-number(right["value"])
                tol=max(1.e-10,number(left.get('rounding',0))+number(right.get('rounding',0)))
                comparisons.append(dict(scenario=state,delta=dif,tolerance=tol,refs=[left["ref"],right["ref"]]))
            if len(comparisons)<2: continue
            journal.metrics["explicit_state_pairs"]+=1
            journal.metrics["explicit_state_deltas"]+=len(comparisons)
            mn=min(comparisons,key=lambda t:t['delta']+t["tolerance"])
            mx=max(comparisons,key=lambda t:t['delta']-t["tolerance"])
            flip=min(-mn["delta"]-mn["tolerance"],mx["delta"]-mx["tolerance"])
            record=dict(pair=[a,b],family=key[0],per=key[1],points=comparisons,opposed=flip>0)
            result.append(record)
            if flip>0:flips.append((flip,record,mn,mx))
        if flips:
            _,pair,lo,hi=max(flips,key=lambda t:t[0])
            journal.metrics["explicit_state_flips"]+=len(flips)
            journal.finding("SCENARIO_DIRECTION",QUESTION,{s for _,p,_,_ in flips for s in p["pair"]},
                            lo["refs"]+hi["refs"],
                            f"按同一类、同一归一单位检视，已给出的同名工况中有 {len(flips)} 对差值换向。",
                            "核对同名工况能否并存及功能是否可比。只检视条件稳健性，不预设存在比较主张，不得将情景当置信限。",
                            details=dict(pair=pair["pair"],family=key[0],basis=key[1],left_minus_right=[lo,hi]))
    journal.proofs["same_state"]=result


def contributions(j, records, links):
    """Crosswalk activities, stated factors and contributions by explicit model and source keys."""
    # links: per native case; an omission is a *finding* only for ledgers that declare completeness.
    views=defaultdict(list)
    factors=defaultdict(lambda:defaultdict(list))
    grouped=defaultdict(list)
    effect=defaultdict(list)
    for r in records:
        key=r["key"]
        x=links.get(key)
        if not x:
            j.metrics["unbound_drivers"]+=1
            continue
        entry={k:v for k,v in r.items() if k not in ("ref","key")}
        entry["ref"]=r["ref"]
        views[key].append(entry)
        try:
            q,ef=map(number,(r["activity"],r["ef"]))
            value=q*ef
            delta=number(r["contribution"])-value
            dq,de,ds=(number(r.get(k,0)) for k in ("q_error","ef_error","c_error"))
            if min(dq,de,ds)<0:raise Insufficient("负舍入误差")
            tol=abs(ef)*dq+abs(q)*de+dq*de+ds
            j.metrics["multiplications_checked"]+=1
            if not same(delta,0,abs_tol=max(tol,1.e-10*max(1,abs(value)))):
                grouped[("COEFFICIENT_PRODUCT","量与强度的积和分项值不符")].append((x,r,delta,tol))
            if r.get("factor_key"):
                tag=(str(r["factor_key"]),r.get("factor_version"),r.get("denominator"),r.get("context"))
                factors[tag][x["subject"]].append(dict(key=key,ef=ef,abs_tol=de,ref=r["ref"],q=q))
                effect[tag].append(dict(subject=x["subject"],case=key,d_result_d_ef=q,contribution=value,ref=r["ref"]))
        except (KeyError,ValueError,ArithmeticError):
            j.metrics["unknown_multiplications"]+=1
    for key,x in links.items():
        if x.get("complete_ledger") and views[key]:
            subtotal=fsum(number(t["contribution"])for t in views[key])
            eps=fsum(number(t.get("c_error",0))for t in views[key])+number(x.get("rounding",0))
            if not same(subtotal,x["value"],abs_tol=eps):
                grouped[("CONTRIBUTION_SUM","完整分项表与结果不一致")].append((x,views[key][0],subtotal-x["value"],eps))
            j.metrics["sums_checked"]+=1
    for (code,label),bad in grouped.items():
        j.finding(code,ERROR,[x["subject"]for x,*_ in bad],[w for x,r,_,__ in bad for w in (x["ref"],r["ref"])],
                  label+"，已计入明示精度。","按原始单位、场景、折算倍数及舍入精度逐行核对。",
                  details=dict(count=len(bad),examples=[dict(ref=r["ref"],delta=d,tolerance=t)for x,r,d,t in bad[:5]]))
    summaries=[]
    for tag,by_subject in factors.items():
        rows=[v for vals in by_subject.values() for v in vals]
        if len(by_subject)>1:
            j.metrics["shared_ledger_parameters"]+=1
        lo=max(x["ef"]-x["abs_tol"] for x in rows)
        hi=min(x["ef"]+x["abs_tol"] for x in rows)
        conflict=hi<lo and not same(hi,lo)
        if conflict:
            j.finding("DRIVER_DISAGREEMENT",QUESTION,list(by_subject),[x["ref"]for x in rows],
                      "同一显式参数标识、分母及上下文出现不同强度，精度区间不交。",
                      "复核分厂、期间、来源和条件覆盖。若是有意覆盖应区分键并检验全部下游。",
                      details=dict(identity=tag,min=min(x["ef"] for x in rows),max=max(x["ef"] for x in rows)))
        summaries.append(dict(identity=list(tag),affected=sorted(by_subject),rows=effect[tag],conflict=conflict))
    j.proofs["ledger_drivers"]=summaries
