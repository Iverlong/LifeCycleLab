"""Shared variables and counterexamples. All extrema are conditional on the supplied bounds."""
from __future__ import annotations

from collections import defaultdict
from itertools import combinations
from math import fsum
from core.challenge import box, difference, witness
from core.contract import ContractError
from core.polytope import Region
from .facts import Insufficient, ERROR, QUESTION, GAP, number, same, as_unit


def propagation(graph, starts):
    """Trace shared objects to *every* downstream consumer. Cycles are legal here."""
    seen=set(starts)
    todo=list(seen)
    while todo:
        key=todo.pop()
        for target in graph.get(key,()):
            if target not in seen:
                todo.append(target)
                seen.add(target)
    return sorted(seen)


def interval(rec):
    low, point, high=map(number,rec["values"])
    if low>point or point>high:
        raise Insufficient("给定范围未覆盖标称值")
    return dict(values=[low,point,high])


def paired_bounds(a,b,factors):
    """Two affine totals over one consistent factor box with feasible joint witnesses."""
    coeffs=difference(a,b)
    book={k:interval(factors[k])for k in a.keys() | b.keys()}
    def end(w):
        v,point=box(coeffs,book,orientation=w,keep=True)
        left,right=witness(a,point,book),witness(b,point,book)
        if not same(v,left-right,abs_tol=1e-10*max(1.,abs(left),abs(right))):
            raise Insufficient("端点回代失败")
        return dict(delta=v,x=point,left=left,right=right)
    lo,hi=end(1),end(-1)
    return dict(low=lo, high=hi, base=witness(coeffs,{},book),
                changes_sign=lo["delta"] < -1e-10 and hi["delta"] > 1e-10,
                cancels=sorted(k for k in a.keys()&b.keys() if a[k]==b[k] and a[k]!=0))


def portfolio(journal, vectors, factors):
    """Never infer independence, distributions or scenario-by-scenario pairing from names."""
    by_scope=defaultdict(list)
    affected=defaultdict(set)
    risks=defaultdict(list)
    n=0
    pair_log=[]
    for row in vectors:
        for key,q in row["coeff"].items():
            if q: affected[key].add(row["subject"])
        if row.get("comparison_group") and row.get("basis_unit"):
            by_scope[(row["comparison_group"],row["basis_unit"])].append(row)
    for scope,members in sorted(by_scope.items()):
        for a,b in combinations(members,2):
            if a["subject"]==b["subject"]:
                continue
            try:
                z=paired_bounds(a["coeff"],b["coeff"],factors)
            except (KeyError,Insufficient,TypeError):
                journal.metrics["comparisons_missing_bounds"]+=1
                continue
            n+=1
            ix=[a["subject"],b["subject"]]
            pair_log.append(dict(pair=ix, scope=list(scope),**z))
            if z["changes_sign"]:
                risks[scope].append((ix,z,[a["ref"],b["ref"]]))
    journal.metrics["common_factor_comparisons"]+=n
    journal.metrics["shared_factors"]+=sum(1 for v in affected.values() if len(v)>1)
    journal.proofs["correlated_extrema"]=pair_log
    journal.proofs["consumers"]={k:sorted(v) for k,v in sorted(affected.items())}
    for scope,pairs in risks.items():
        # Show the strictest reversible margin first, not the largest nominal footprint.
        def margin(rec):
            z=rec[1]
            return min(-z['low']['delta'],z['high']['delta'])
        (x,y), proof, refs=max(pairs,key=margin)
        refs=list(refs)+[factors[k]["ref"]for k in proof["low"]["x"] if factors[k].get("ref")]
        journal.finding("SHARED_REVERSAL",QUESTION,{pid for ids,_,_ in pairs for pid in ids},refs,
                        f"同一组参数取值传给所有对象时，{len(pairs)} 对结果仍存在相反方向的条件反例。",
                        "先核对功能、阶段和取值能否共同成立，再决定是否保留排序。这里改变的是给定范围内的变量，未声称极端组合有已知概率。",
                        details=dict(pair=[x,y],scope=list(scope),**proof))


def joint_test(block, drop=()):
    """Bounded nonnegative enterprise quantities, coupled by actual linear observations."""
    columns=sorted(block["variables"])
    if not columns or not block.get("scope") or not block.get("unit"):
        raise Insufficient("缺少变量、口径或单位")
    target=block["unit"]
    r=Region(columns)
    for j,k in enumerate(columns):
        d=block["variables"][k]
        if not d.get('scope') or d["scope"]!=block["scope"]:
            raise Insufficient("对象与总量范围未对齐")
        lo,hi=(as_unit(d[a],d["unit"],target)for a in ("min","max"))
        if not (0<=lo<=hi):
            raise Insufficient("变量没有明示的非负有界区间")
        r.interval("bounds-"+str(j),r.unit(k),lo,hi,normal=max(1.,abs(hi)))
    for i,o in enumerate(block["constraints"]):
        if i in drop:
            continue
        if o.get('scope')!=block["scope"] or not o.get("complete"):
            raise Insufficient("未证同口径、覆盖完整或允许联立")
        if not set(o["coeff"])<=set(columns) or not o["coeff"]:
            raise Insufficient("约束成员不明")
        v=[number(o["coeff"].get(k,0)) for k in columns]
        lo,hi=(as_unit(o[h],o["unit"],target) if o.get(h) is not None else None for h in ("min","max"))
        norm=max(1.,*(abs(x) for x in (lo,hi) if x is not None),0.)
        r.interval("observation-"+str(i), v, lo,hi,normal=norm)
    sol=r.solve()
    out={"feasible":sol["feasible"],"primal_or_dual":sol,"system":r.export(),"ranges":{}}
    if sol["feasible"]:
        for k in columns:
            lo,hi=r.solve(r.unit(k)),r.solve(-r.unit(k))
            if not lo["feasible"] or not hi["feasible"]:
                raise Insufficient("同一系统的可行性不稳定")
            out["ranges"][k]=[lo["value"],-hi["value"]]
    return out


def analyze_joint(journal,blocks):
    journal.proofs['joint']=[]
    for block in blocks:
        refs=[block['ref']]+[v["ref"] for v in block.get('constraints',[]) if "ref" in v]
        ids=block.get('subjects',[])
        try:
            if not block.get("constraints"):
                raise Insufficient("没有可联合的独立约束")
            proof=joint_test(block)
            test=[]
            for i,o in enumerate(block['constraints']):
                z=joint_test(block,drop=(i,))
                delta={}
                if proof["feasible"] and z["feasible"]:
                    for k,(lo,hi) in proof["ranges"].items():
                        a,b=z["ranges"][k]
                        if not (same(a,lo) and same(b,hi)):
                            delta[k]=(b-a)-(hi-lo)
                test.append(dict(omitted=i,ref=o.get('ref'),feasible=z['feasible'],widening=delta))
            journal.metrics['joint_checked']+=1
            journal.proofs['joint'].append(dict(refs=refs,proof=proof,ablation=test))
            if not proof['feasible']:
                journal.finding("JOINT_CONFLICT",QUESTION,ids,refs,
                                "在记录的成员、上下界和总量条件下没有联合解。",
                                "先验证成员覆盖、时期、单位和边界，逐条撤去观测重解，不能仅凭不可行归责某一项。",
                                details=dict(removed_restores=[z['ref'] for z in test if z['feasible']]))
        except (ValueError,KeyError,TypeError,ContractError,ArithmeticError) as ex:
            journal.finding('JOINT_UNKNOWN',GAP,ids,refs,"给定材料无法可靠建立企业联合约束。",
                            "确认分母、成员范围和同量纲观测。",details=dict(reason=str(ex)[:100]))
