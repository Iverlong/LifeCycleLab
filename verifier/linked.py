"""Numerical and semantic reconciliation across producer tables, raw sources and matrices."""
from __future__ import annotations
from collections import defaultdict,Counter
from math import fsum
from .facts import ERROR, GAP, QUESTION, Insufficient, same, number, as_unit, json_bytes, compact
from .checks import check_balances
from .tables import entries, mapped, keyed


class Rows:
    """One diagnostic per error family; retain all line-level particulars in the proof."""
    def __init__(self,j):
        self.j=j
        self.groups=defaultdict(list)

    def flag(self,code,case,refs,key,observed,expected,status=ERROR):
        self.groups[code,status].append(dict(subject=case["subject"],case=case.get("scenario"),
                                            refs=refs,field=key,observed=observed,expected=expected))

    def eq(self,code,case,refs,key,x,y,*,numeric=True,status=ERROR):
        self.j.metrics["cross_file_checks"]+=1
        if x is None and y is None:return
        try:ok=same(x,y) if numeric else x==y
        except Insufficient:
            self.flag(code,case,refs,key,x,y,GAP)
            return
        if not ok:self.flag(code,case,refs,key,x,y,status)

    def emit(self):
        index={}
        for (code,status),items in sorted(self.groups.items()):
            id_=self.j.finding(code,status,[t["subject"] for t in items],[r for t in items for r in t['refs']],
                     f"交付文件对齐时，{len(items)} 处字段未能相互印证。",
                     "请按定位核对两处字段、模型键、参考量、精度及口径。缺失不推定为零。",details=dict(n=len(items),examples=items[:4]))
            index[id_]=items
        self.j.proofs["row_anomalies"]=index


def bind_cases(j,src,cfg,cases,rows,method,method_data):
    keys=["subject","scenario"]
    inventory=keyed(mapped(src,cfg["inventory"]),keys)
    runtime=keyed(mapped(src,cfg["cases"]),keys)
    origins={loc:r for loc,r in entries(src,cfg["inventory"])}
    reported={loc:r for loc,r in entries(src,cfg["cases"])}
    original={loc:r for loc,r in entries(src,cfg["processes"])}
    processes=defaultdict(list)
    by_key={(r["subject"],r["scenario"]):r for r in cases.values()}
    for p in mapped(src,cfg["processes"]):
        processes[(p["subject"],p["scenario"])].append(p)
    for label,table in [("processes",processes),("inventory",inventory),("cases",runtime)]:
        for key in set(table)-set(by_key):
            r=table[key][0] if label=="processes" else table[key]
            rows.flag("UNPAIRED_TABLE",r,[r["ref"]],label,key,None,GAP)
    j.metrics["process_rows"]=sum(map(len,processes.values()))
    bygas=method_data.get("flows",{}) if method_data else {}
    balances=[]
    trace={}
    coverage=defaultdict(list)
    for key,c in by_key.items():
        if key not in runtime or key not in inventory or not processes.get(key):
            rows.flag("MISSING_TABLE",c,[c["ref"]],"table",key,None,GAP)
            continue
        tab,inv=runtime[key],inventory[key]
        raw=origins[inv["ref"]]
        display=reported[tab["ref"]]
        trace[c["key"]]=dict(index=c["ref"],report=tab["ref"],inventory=inv["ref"],process_count=len(processes[key]))
        targets=[(c,tab,[("method","method"),("basis","unit"),("path","path"),("model_id","model_id")]),
                 (inv,tab,[("site","site"),("basis","unit"),("packaging","packaging")])]
        for left,right,pairs in targets:
            for k,v in pairs:
                if k in left and v in right:
                    rows.eq("MODEL_METADATA",c,[left["ref"],right["ref"]],k,left[k],right[v],numeric=False)
        rows.eq("CASE_RESULT",c,[tab["ref"],c["result"]],"reported",tab.get("reported"),c.get("value"))
        rows.eq("NET_REFERENCE",c,[tab["ref"],inv["ref"]],"net",tab.get("net"),inv.get("net"))
        for rule in cfg.get("balance",[]):
            measures=[rule["target"],*rule["components"]]
            if not all(k in raw for k in measures):
                rows.flag("MASS_COLUMNS",c,[inv["ref"]],"missing",[k for k in measures if k not in raw],None,GAP)
                continue
            total=raw[rule["target"]]
            if total in ("",None): continue
            known={k:number(raw[k]) for k in rule["components"] if raw[k] not in ("",None)}
            if not known:continue
            parts=fsum(known.values())
            pad=number(total)-parts
            missing=sorted(set(rule["components"])-set(known))
            if rule.get('complete') and not missing:
                bid=f"{c['key']}/{rule['target']}"
                flows=[dict(amount=q,unit=rule['unit'],scope=bid,direction="output") for q in known.values()]
                flows.append(dict(amount=total,unit=rule["unit"],scope=bid,direction="input"))
                balances.append(dict(complete=True,subjects=[c["subject"]],scope=bid,ref=inv["ref"],
                                     unit=rule["unit"],flows=flows,residual_by_definition=bool(rule.get("residual"))))
            else:
                j.metrics["mass_bounds"]+=1
                if min(known.values())<0:rows.flag("MASS_SIGNS",c,[inv["ref"]],rule["target"],known,None,QUESTION)
                elif pad < -1.e-10:
                    rows.flag("MASS_EXCESS",c,[inv["ref"]],rule["target"],parts,number(total))
            named=rule.get("residual")
            fraction=known[named]/number(total) if named in known and number(total)>0 else None
            coverage[rule['target']].append(dict(case=c["key"],parts=known,known_sum=parts,pad=pad,missing=missing,
                                                  residual=named,share=fraction,ref=inv["ref"]))
        data=j.proofs["native"].get(c["key"],{})
        if not data.get('from_sources',{}).get('nodes'):
            rows.flag("MISSING_ORIGIN",c,[c['prepared'],inv['ref']],"node mapping",None,"TIDAS",GAP)
            continue
        graph=src.json(c['prepared'])['numeric']
        nodes={tuple(t['process']):t for t in data["from_sources"]["nodes"]}
        proc=keyed(processes[key],["key"])
        by_pid=keyed(processes[key],["id","version"])
        matched=nodes.keys()&by_pid.keys()
        if set(matched)!=nodes.keys() or set(matched)!=by_pid.keys():
            rows.flag("PROCESS_ID",c,[c["prepared"],*[x["ref"]for x in processes[key]]],"id/version",
                      sorted(by_pid.keys()-nodes.keys()),sorted(nodes.keys()-by_pid.keys()),QUESTION)
        entries_by_pos={nodes[k]["pos"]:by_pid[k]["key"] for k in matched}
        grouped=defaultdict(list)
        for pair in sorted(matched):
            p,node=by_pid[pair],nodes[pair]
            r=[p["ref"],node["ref"],c["prepared"]]
            pos=node["pos"]
            for dst,src_key,num in [("unit","unit",False),("activity","activity",True),
                                    ("contribution","contributions",True),("label","name",False)]:
                if src_key in node:
                    rows.eq("PROCESS_"+dst.upper(),c,r,p["key"],p[dst],node[src_key],numeric=num,
                            status=QUESTION if dst=="label" else ERROR)
            if p.get("contribution") is not None:grouped[p["stage"]].append(number(p["contribution"]))
            if p["inputs"] and len(entries_by_pos)==len(graph["views"]):
                declared=json_bytes(p["inputs"].encode())
                needed={entries_by_pos[t]:arr[pos] for t,arr in enumerate(graph["a"]) if arr[pos]}
                if set(declared)!=set(needed) or any(not same(declared[k],v) for k,v in needed.items()):
                    rows.flag("PROCESS_EDGES",c,r,p["key"],declared,needed)
                j.metrics["adjacency_rows"]+=1
            cols=original[p["ref"]]
            for gas,g in bygas.items():
                key_g=cfg["processes"]["per_gas"].replace("{gas}",gas)
                if key_g not in cols:continue
                cell=cols[key_g]
                axis=[n for n,t in enumerate(graph["inventoryAxes"]) if
                      (t["flow"]["id"],t["flow"]["version"],t["unit"],t["direction"])==
                      (g["id"],g["version"],g["unit"],g["direction"])]
                if len(axis)>1: continue
                target=graph["b"][axis[0]][pos] if axis else None
                if cell not in (None,"") or target:
                    rows.eq("GAS_COEFFICIENT",c,r,key_g,cell,target)
        for stage,arr in grouped.items():
            subtotal=fsum(arr)
            if stage in display and (display[stage] or subtotal):
                rows.eq("STAGE_SUM",c,[tab["ref"],*[p["ref"] for p in processes[key] if p["stage"]==stage]],
                        stage,display[stage],subtotal)
            elif subtotal and stage not in display:
                rows.flag("STAGE_HEADER",c,[tab["ref"]],stage,subtotal,None,GAP)
        if grouped:
            rows.eq("AGGREGATE",c,[tab["ref"],c["prepared"]],"all_direct",fsum(fsum(v)for v in grouped.values()),c.get("value"))
        for col,u,token in cfg.get("bindings",[]):
            p=proc.get((token,))
            value=raw.get(col)
            if not p and value in ("",None):continue
            refs=[inv["ref"]]+([p["ref"]] if p else [])
            if value in ("",None) or not p:
                rows.flag("PHYSICAL_BINDING",c,refs,col,value,token,GAP)
                continue
            try:
                eq=as_unit(p["activity"],p["unit"],u)
            except Insufficient:
                rows.flag("ACTIVITY_UNIT",c,refs,col,p["unit"],u,QUESTION)
                continue
            rows.eq("ACTIVITY_QUANTITY",c,refs,col,value,eq)
            j.metrics["matched_activities"]+=1
        if "adjoint" in data:
            for g,flow in bygas.items():
                k=cfg["processes"]["total_gas"].replace("{gas}",g)
                if k not in display:continue
                vals=[fsum(x*y for x,y in zip(row,data["adjoint"]["activity"])) for t,row in zip(graph["inventoryAxes"],graph["b"])
                      if (t["flow"]["id"],t["flow"]["version"],t["direction"],t["unit"])==
                      (flow["id"],flow["version"],flow["direction"],flow["unit"])]
                if len(vals)==1 and (vals[0] or display[k]):
                    rows.eq("INVENTORY_TOTAL",c,[tab["ref"],c["prepared"]],k,display[k],vals[0])
        j.metrics["matched_cases"]+=1
    check_balances(j,balances)
    j.proofs["table_links"]=trace
    j.proofs['partial_mass']=dict(coverage)
    return inventory,processes
