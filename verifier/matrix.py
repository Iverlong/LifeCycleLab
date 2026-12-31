"""Port reconstruction for simple foreground models.

Deliberately fail closed on allocation, coproducts, conversion, overrides, removals,
cut-offs and waste models. Numerical replay (replay.py) remains independent.
"""
from collections import defaultdict
import math

from .facts import ERROR, GAP, QUESTION, Insufficient, number, same


def flow(e):
    f=e["flow"]
    return (f["id"],f["version"],e["unit"])


def elem(e):
    return (*flow(e),e["direction"])


def condition(ok, reason):
    if not ok:
        raise Insufficient(reason)


def unique_index(xs, key):
    out={}
    for x in xs:
        label=key(x)
        condition(label not in out, "坐标重复")
        out[label]=x
    return out


def reconstruct(pre, method=None):
    """Rebuild A, B from declared ports. Rebuild C only where a separate factor table exists."""
    model=pre["model"]
    n=pre["numeric"]
    condition(not model.get("overrides") and not model.get("cutoffs"),"覆盖值或截断存在")
    processes=unique_index(model["instances"],lambda x:x["id"])
    views=n["views"]
    r=len(views)
    b=len(n["inventoryAxes"])
    condition(0 < r and 0 < b and r*(b+r)<18_000_000,"矩阵不在核查范围")
    by_id=unique_index(views,lambda x:x["port"]["instanceId"])
    condition(processes.keys()==by_id.keys(),"过程与单一参考口不一一对应")
    axes=unique_index(n["inventoryAxes"],elem)
    axis_pos={k:i for i,k in enumerate(axes)}
    col={k:i for i,k in enumerate(by_id)}
    outputs={}
    inputs={}
    direct=defaultdict(list)
    paths=defaultdict(list)
    a=[[0.]*r for _ in range(r)]
    raw_issues=[]
    for key,p in processes.items():
        v=by_id[key]
        j=col[key]
        xs=unique_index(p["exchanges"],lambda x:x["id"])
        pivot=number(v["pivot"])
        ref_id=v["port"]["exchangeId"]
        ref=xs[ref_id]
        condition(ref_id==p["referenceExchangeId"] and ref["direction"]=="Output" and
                  ref["kind"]=="Product flow" and pivot>0,"非单参考产出")
        condition(same(pivot,ref["amount"]) and flow(ref)==flow(v),"参考口换算需要额外依据")
        outputs[(key,ref_id)]=ref
        for local,e in xs.items():
            condition(not e.get("allocations"),"存在分配")
            if local==ref_id:
                continue
            q=number(e["amount"])
            condition(q>=0,"负流方向需另判")
            if e["kind"]=="Elementary flow" and e["direction"]=="Output":
                direct[(axis_pos[elem(e)],j)].append(q/pivot)
            elif e["kind"]=="Product flow" and e["direction"]=="Input":
                inputs[(key,local)]=e
            else:
                raise Insufficient("非单产出或排放流")
    linked=set()
    for link in model["connections"]:
        supply,consume=[(link[k]["instanceId"],link[k]["exchangeId"]) for k in ("supplier","consumer")]
        condition(consume not in linked and supply in outputs and consume in inputs,"非唯一配对的供需口")
        linked.add(consume)
        src,dest=outputs[supply],inputs[consume]
        condition(flow(src)==flow(dest) and (not src.get("unitIdentity") or not dest.get("unitIdentity") or
                  src["unitIdentity"]==dest["unitIdentity"]),"连接两端的流、版本或单位身份需要独立核实")
        paths[(col[supply[0]],col[consume[0]])].append(number(dest["amount"])/number(by_id[consume[0]]["pivot"]))
    condition(linked==set(inputs),"有未关联输入")
    for (i,j),xs in paths.items():
        a[i][j]=math.fsum(xs)
    inv=[[math.fsum(direct.get((i,j),())) for j in range(r)] for i in range(b)]
    checks={"a":a,"b":inv}
    factors=0
    if method:
        manifest=method["method"]
        book=unique_index(method["flows"].values(),lambda x:(x["id"],x["version"],x["unit"],x["direction"]))
        for k,y in enumerate(n["methodAxes"]):
            if (manifest["id"],manifest["version"])!=(y["id"],y["version"]):
                continue
            for ix,i in axis_pos.items():
                if ix not in book: continue
                factors+=1
                expected=number(book[ix]["cf"])
                actual=number(n["c"][k][i])
                if not same(actual,expected,abs_tol=1e-12,rel_tol=1e-9):
                    raw_issues.append(dict(matrix="c",row=k,column=i,expected=expected,actual=actual))
    for name,m in checks.items():
        arr=n[name]
        condition(len(arr)==len(m) and all(len(row)==r for row in arr),"矩阵形状不符")
        for i,row in enumerate(m):
            for j,x in enumerate(row):
                value=number(arr[i][j])
                if not same(value,x,abs_tol=1e-12,rel_tol=1e-9):
                    raw_issues.append(dict(matrix=name,row=i,column=j,expected=x,actual=value))
    return dict(connections=len(linked),direct_coordinates=len(direct),a_b_cells=(r+b)*r,
                cf_cells=factors, cf_total=b*len(n['methodAxes']), conflicts=raw_issues)


def run_ports(journal, work, method, source_ref=None):
    """Work consists of pairs (case metadata, numeric preparation). Aggregate only like failures."""
    groups=defaultdict(list)
    proof={}
    for case,pre in work:
        try:
            data=reconstruct(pre,method)
            proof[case["key"]]=data
            journal.metrics["port_models"]+=1
            journal.metrics["links_checked"]+=data["connections"]
            journal.metrics["factor_cells_checked"]+=data["cf_cells"]
            if data["conflicts"]:
                groups[("mismatch","")].append((case,data["conflicts"]))
            if data["cf_total"]>data["cf_cells"]:
                groups[("unverified_cf","表征因子缺少独立同版本表")].append((case,None))
        except (KeyError,ValueError,TypeError,IndexError,ArithmeticError) as ex:
            reason=str(ex) if isinstance(ex,Insufficient) else type(ex).__name__
            groups[("limited",reason)].append((case,None))
    journal.proofs["ports"]=proof
    for (kind,reason),rows in groups.items():
        refs=[x["prepared"]+"#model" for x,_ in rows]
        ids=[x["subject"] for x,_ in rows]
        if source_ref: refs.append(source_ref)
        if kind=="mismatch":
            journal.finding("PORT_DELTA",ERROR,ids,refs,"单一产出、无分配和显式同单位连接下，由交换量或因子表推得的坐标与交付矩阵不同。",
                            "核实下标、参考产出、版本和重建数据源。坐标从零起计。",details={x["key"]:z for x,z in rows})
        else:
            journal.finding("PORT_"+kind.upper(),GAP,ids,refs,"部分端口或表征系数不能确认。模型仍独立执行数值重解。",
                            "核对分配、方向、覆盖关系及同版本因子表的适用性。",details=dict(reason=reason,models=len(rows)))
