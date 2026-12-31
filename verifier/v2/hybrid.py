"""Limited counterfactuals from disjoint observed matrix changes.

All joins are conditional. Column names alone do not prove physical equivalence.
We do not generate or edit any producer result or prescribe which driver to test.
"""
from __future__ import annotations
from collections import Counter, defaultdict
from itertools import combinations
import numpy as np
from ..facts import same, Insufficient, number, json_bytes, QUESTION
from ..tables import mapped
from ..matrix import condition, unique_index, elem


def stable_solve(a,b,cf,y,stages):
    """No first-order extrapolation. Respect feedback in the technical system."""
    mat=np.eye(len(y))-a
    condition(np.all(np.isfinite(mat)) and len(y)<501 and np.min(a)>=0 and
              np.linalg.cond(mat)<1e10, "unstable")
    condition(max(abs(np.linalg.eigvals(a)))<1.-1.e-10,"unproductive_cycle")
    x=np.linalg.solve(mat,y)
    condition(np.min(x)>=-1e-11 and np.allclose(mat@x,y,rtol=1e-9,atol=1e-11),"invalid_activity")
    impact=(cf @ b)*x
    condition(np.isfinite(impact).all(),"nonfinite")
    group=defaultdict(float)
    for k,value in zip(stages,impact,strict=True):group[k]+=float(value)
    order=sorted(group,key=lambda k:(-group[k],k))
    leader=order[0] if len(order)>1 and group[order[0]]>0 and not same(group[order[0]],group[order[1]]) else None
    return dict(total=float(sum(group.values())),stages=dict(group),leader=leader,activity=x.tolist())


def index_matrix(j,src,proc,case):
    uid=case['key']
    proof=j.proofs['native'][uid]
    condition(not any(r["code"].startswith("NATIVE_") and case["prepared"] in r["references"] for r in j.findings),"failed_reference")
    condition(uid in j.proofs['ports'] and not j.proofs['ports'][uid]['conflicts'] and
              not proof.get("issues") and not proof['from_sources']['deltas'],"incomplete_binding")
    graph=src.json(case['prepared'])["numeric"]
    nodes=unique_index(proof['from_sources']['nodes'],lambda x:tuple(x['process']))
    book=unique_index(proc,lambda x:(x["id"],x["version"]))
    condition(set(nodes)==set(book) and len(nodes)==len(graph["y"]),"ambiguous_nodes")
    ids=sorted(nodes,key=lambda x:book[x]["key"])
    keys=[book[t]["key"] for t in ids]
    condition(len(keys)==len(set(keys)) and all(keys),"ambiguous_keys")
    order=[nodes[t]["pos"] for t in ids]
    where=unique_index(list(enumerate(graph['inventoryAxes'])),lambda x:elem(x[1]))
    coords=sorted(where)
    gas=[where[t][0]for t in coords]
    refs=[book[t]["ref"]for t in ids]
    sign=[]
    for t in ids:
        row=book[t]
        condition(row["unit"]==nodes[t]["unit"] and row["stage"],"unit_stage")
        sign.append((row["key"],row["stage"],row["unit"]))
    axis=[i for i,x in enumerate(graph['methodAxes']) if x["id"]+"@"+x["version"]==case["method"]]
    condition(len(axis)==1,"indicator")
    a=np.asarray(graph['a'],dtype=float)[np.ix_(order,order)]
    b=np.asarray(graph['b'],dtype=float)[np.ix_(gas,order)]
    cf=np.asarray(graph['c'][axis[0]],dtype=float)[gas]
    y=np.asarray(graph['y'],dtype=float)[order]
    stages=[x[1] for x in sign]
    baseline=stable_solve(a,b,cf,y,stages)
    condition(same(baseline["total"],case["value"]),"total")
    return dict(signature=(sign,coords,case["method"],case["basis"],case["impact_unit"]),
                refs=refs,a=a,b=b,cf=cf,y=y,stages=stages,solution=baseline,key=case["key"],ref=case["ref"])


def changed(base,alternative):
    condition(base["signature"]==alternative["signature"],"process_scope_or_axis")
    for key in ["y","cf"]:
        condition(np.array_equal(base[key],alternative[key]),"changed_demand_or_method")
    changes={}
    for key in ["a","b"]:
        before,after=base[key],alternative[key]
        for i,k in zip(*np.nonzero(before!=after)):
            changes[key,int(i),int(k)]=float(after[i,k])
    condition(changes,"no_differences")
    return changes


def combine(base,left,right):
    pair=[changed(base,x) for x in (left,right)]
    condition(not set(pair[0])&set(pair[1]),"overlapping_coordinates")
    arrays={k:base[k].copy()for k in ["a","b"]}
    proof=[]
    for role,patch in zip([left,right],pair):
        for (mat,i,k),q in sorted(patch.items()):
            arr=arrays[mat]
            proof.append(dict(source=role['key'],matrix=mat,row=i,column=k,driver=base["signature"][0][k][0],
                              flow=base["signature"][0][i][0] if mat=="a" else base["signature"][1][i],
                              before=float(arr[i,k]),after=q,refs=[base["refs"][k],role["refs"][k]]))
            arr[i,k]=q
    total=stable_solve(arrays['a'],arrays['b'],base["cf"],base["y"],base["stages"])
    parts=[x["solution"]for x in (base,left,right)]
    additive=parts[1]["total"]+parts[2]["total"]-parts[0]["total"]
    switch=bool(parts[0]["leader"] and total["leader"] and total["leader"]!=parts[0]["leader"])
    both=switch and all(x['leader']==parts[0]['leader']for x in parts[1:])
    return dict(refs=[x["ref"]for x in (base,left,right)],total=total,initial=parts,
                changes=proof,interaction=total["total"]-additive,additive=additive,
                leader_change=switch,only_joint=both)


def run(j,src,cfg):
    if not cfg.get("processes") or not cfg.get("base"):return
    rows=defaultdict(list)
    for r in mapped(src,cfg["processes"]):
        rows[r["subject"],r["scenario"]].append(r)
    idx=defaultdict(list)
    for x in j.proofs["cases"].values():idx[x["subject"]].append(x)
    skipped=[]
    proofs=[]
    for subject,cases in sorted(idx.items()):
        ok=[x for x in cases if x["scenario"]==cfg["base"] and "value"in x]
        if len(ok)!=1:continue
        origin=ok[0]
        systems=[]
        for r in sorted(cases,key=lambda x:x["key"]):
            if r is origin or not r.get("parameters"):continue
            try:
                opts=json_bytes(r["parameters"].encode())
                condition(isinstance(opts,dict) and len(opts)==1,"not_one_change")
                alt=index_matrix(j,src,rows[subject,r["scenario"]],r)
                systems.append((opts,alt))
            except (ValueError,KeyError,TypeError,ArithmeticError,np.linalg.LinAlgError) as err:
                skipped.append(dict(refs=[r["ref"]],reason=str(err) if isinstance(err,Insufficient) else type(err).__name__))
        if len(systems)<2:continue
        try:
            base=index_matrix(j,src,rows[subject,origin['scenario']],origin)
        except (ValueError,KeyError,TypeError,ArithmeticError,np.linalg.LinAlgError) as err:
            skipped.append(dict(refs=[origin["ref"]],reason="unknown_origin"))
            continue
        for (pa,a),(pb,b) in combinations(systems,2):
            if pa.keys() & pb.keys():continue
            try:
                proof=combine(base,a,b)
                proof.update(subject=subject,parameters=[pa,pb],basis=origin["basis"],unit=origin["impact_unit"])
                proofs.append(proof)
            except (ValueError,KeyError,TypeError,ArithmeticError,np.linalg.LinAlgError) as err:
                skipped.append(dict(refs=[a["ref"],b["ref"]],reason=str(err)if isinstance(err,Insufficient)else type(err).__name__))
    j.proofs['joint_rebuild']=dict(replayed=proofs,excluded=skipped)
    j.metrics["joint_matrix_replays"]=len(proofs)
    j.metrics["joint_matrix_exclusions"]=len(skipped)
    def importance(x):
        return (int(x["only_joint"]),int(x["leader_change"]),abs(x["interaction"])/max(1e-10,abs(x["initial"][0]["total"])))
    salient=[x for x in proofs if x["leader_change"] or not same(x['additive'],x['total']['total'])]
    if not salient:return
    top=max(salient,key=importance)
    original=top["initial"][0]
    sample={k:top[k]for k in ("subject","parameters","basis","unit","refs","interaction","only_joint")}
    sample.update(original=original["total"],single=[x["total"]for x in top["initial"][1:]],
                  combined=top["total"]["total"],leaders=[x["leader"]for x in top["initial"]]+[top["total"]["leader"]])
    j.finding("JOINT_REBUILD",QUESTION,[t["subject"]for t in salient],[r for t in salient for r in t["refs"]],
        f"按同一组过程键、阶段、单位和基本流合并互不重叠的系数改动并重解，{len(salient)} 组出现非加性或最大已计阶段变化。",
        "检查两项改动能否同时成立、是否还需调整配方和分配约束。这里是保持其他坐标不动的构造检验，不能当作已经观测的联合工况。",
        details=dict(sample=sample,combinations=len(proofs),only_joint=sum(x["only_joint"]for x in salient)))
