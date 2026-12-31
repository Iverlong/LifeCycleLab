"""Trace expressed inputs to an active path without prescribing a model topology."""
from __future__ import annotations
from collections import defaultdict
from ..facts import number, as_unit, same, Insufficient, QUESTION, GAP
from ..tables import mapped, entries, keyed


def trace(quantity, unit, key, processes, port_values):
    if not key:
        return "no_binding", None
    if key not in processes:
        return "no_process", None
    row = processes[key]
    try:
        if not same(quantity, as_unit(row["activity"], row["unit"], unit)):
            return "different_activity", row["ref"]
        node = port_values[(row["id"],row["version"])]
        if not same(node["activity"],row["activity"]):
            return "different_activity",row["ref"]
        if not same(node["intensity"],0,abs_tol=1e-14):
            return "active",row["ref"]
        return "zero_net",row["ref"]
    except (ValueError, KeyError, TypeError):
        return "unknown_path",row["ref"]


def check_inventory(j,src,cfg):
    spec=cfg.get("inventory")
    if not spec or not cfg.get("processes") or not cfg.get("base"):
        return
    records=keyed(mapped(src,spec),["subject","scenario"])
    raw=dict(entries(src,spec))
    rows=defaultdict(dict)
    for r in mapped(src,cfg["processes"]):
        rows[r["subject"],r["scenario"]][r["key"]]=r
    binding=defaultdict(list)
    for col,u,proc in cfg.get("bindings",[]):
        binding[col].append((u,proc))
    definitions=defaultdict(set)
    for rule in cfg.get("balance",[]):
        for col in rule.get("components",[]):
            if col!=rule.get("residual"):
                definitions[col].add(rule["unit"])
    # The input's own names are the only association with model components.
    # An unbound field may be included in an aggregate. Never infer an emission factor.
    observations=[]
    covered=defaultdict(list)
    for code,case in sorted(j.proofs.get("cases",{}).items()):
        idx=case["subject"],case["scenario"]
        line=records.get(idx)
        if not line:continue
        row=raw[line["ref"]]
        nodes=j.proofs["native"].get(code,{}).get("from_sources",{}).get("nodes",[])
        ports={tuple(x["process"]):x for x in nodes}
        for col in sorted(set(definitions)|set(binding)):
            if row.get(col) in (None,""):continue
            try:value=number(row[col])
            except Insufficient:continue
            if value<=0:continue
            units=definitions[col] | {u for u,_ in binding[col]}
            if len(units)!=1 or len(binding[col])>1:
                result,ref="ambiguous",None
                unit=None
                token=None
            else:
                unit=next(iter(units))
                token=binding[col][0][1] if binding[col] else None
                result,ref=trace(value,unit,token,rows[idx],ports)
            point=dict(subject=idx[0],variant=idx[1],field=col,amount=value,unit=unit,process=token,
                       result=result,refs=[s for s in [line["ref"],ref,case["ref"]] if s])
            observations.append(point)
            if result=="active":
                covered[idx[0],col].append(point)
    missing=defaultdict(list)
    for o in observations:
        if o["variant"]!=cfg["base"] or o["result"]=="active":continue
        peers=covered.get((o["subject"],o["field"]),[])
        o["other_paths"]=[p["refs"] for p in peers if p["unit"]==o["unit"]]
        missing[o["field"]].append(o)
    j.proofs["path_trace"]=observations
    j.metrics["positive_input_paths"]=len(observations)
    j.metrics["base_fields_requiring_alignment"]=sum(map(len,missing.values()))
    for field,items in sorted(missing.items()):
        direct=any(o["result"] in ("no_process","zero_net","different_activity") for o in items)
        other=sum(bool(z["other_paths"])for z in items)
        refs=[r for t in items for r in t["refs"]]+[r for t in items for t0 in t["other_paths"] for r in t0]
        j.finding("PATH_SCOPE",QUESTION if direct else GAP,[x["subject"] for x in items],refs,
            f"基准清单的 {field} 有正投入，{len(items)} 个对象未沿明示绑定确认同量纲且净影响非零的路径。另有工况能追到路径的对象数为 {other}。",
            "按工艺和核算边界核对原料、后续加工和运输。若已并入其他过程，给出包含关系。若确有缺项，辨别补入前后关键阶段或差额会否改变。没有独立参数时可保留缺口，避免硬加节点或重复计算。",
            details={"field":field,"observations":items,"interpretation":"只核验显式映射。净抵消、合并计量、零负荷流和表外计算均可能合理。"})
    pending=j.proofs.get("unmodelled",[])
    if pending:
        visible=[x for x in pending if x.get("ref")]
        if visible:
            j.finding("SCOPE_HOLD",GAP,[x["id"]for x in visible],[x["ref"]for x in visible],
                f"目录中有 {len(visible)} 个已登记处置但未对应基准工况的对象。",
                "检查现有记录能否确定对象、期间和参考量。区分正式交付、探索情景和有依据的暂缓，缺乏依据时保留未知。",
                details={"entries":[{"subject":x["id"],"ref":x["ref"]}for x in visible]})
