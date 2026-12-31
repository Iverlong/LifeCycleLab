"""Short feedback cards with a complete audit trail kept outside the production handoff."""
from __future__ import annotations
from collections import defaultdict, Counter
import json
from ..facts import ERROR, GAP, QUESTION, sha256

JOINT={"JOINT_REBUILD","JOINT_OBSERVED","STAGE_FRONTIER","JOINT_SCREEN","SHARED_REVERSAL","SCENARIO_DIRECTION","CONDITIONAL_ENDPOINTS"}
SOURCE={"PAGE_CONTEXT","SOURCE_ROUTE","SOURCE_MATERIAL","EMISSION_MEASURE","TEXT_COVERAGE"}
TRACE={"LEDGER_KEY","LINEAGE_DIFFERENCE","CITATION_GRAPH","SOURCE_NOT_LOCAL","ORIGINAL_INDEX"}
COVER={"PATH_SCOPE","SCOPE_HOLD","SEMANTIC_MATERIAL","SEMANTIC_PROCESS","RESIDUAL_BASIS","PHYSICAL_BINDING"}


def topic(row):
    c=row["code"]
    if row["status"]==ERROR:return "内部冲突"
    if c in JOINT:return "共同变化"
    if c in SOURCE:return "原件适用范围"
    if c in TRACE:return "来源连接"
    if c in COVER:return "范围与物料"
    if c.startswith("NATIVE_")or c.startswith("PORT_"):return "数值与端口"
    if c in ("SCALAR_INFERENCE","SHARED_CHANGE","DRIVER_DISAGREEMENT"):return "共同参数"
    return "待辨明条件"


def root(row):
    c,s=row["code"],row["status"]
    ev=row.get("evidence") or {}
    if not isinstance(ev,dict):ev={}
    if s==ERROR:return (s,c,row["id"])
    if c=="PAGE_CONTEXT":
        # Identical pages and common evidence patterns may be registered under aliases.
        return (s,c,ev["root"],tuple(sorted(ev["process_keys"])))
    if c=="SOURCE_MATERIAL":return (s,c,ev.get("role"),tuple(row["subjects"]))
    if c=="SHARED_CHANGE":return (s,c,ev.get("driver"),ev.get("denominator"),tuple(row["subjects"]))
    if c=="PATH_SCOPE":return (s,c,ev["field"])
    return (s,c,tuple(row["subjects"]),tuple(row["references"]))


def impact(row):
    """Ordinal triage of checks, with no case identifiers, material names or numerical target."""
    code=row["code"]
    ev=row.get("evidence",{})
    if not isinstance(ev,dict):ev={}
    level=2 if row["status"]==QUESTION else 1
    strength=0
    if row["status"]==ERROR:level=10
    elif code=="PATH_SCOPE":
        graph=ev["observations"]
        strength=sum(bool(v.get("other_paths"))for v in graph)
        level=8 if strength or row["status"]==QUESTION else 4
    elif code in {"JOINT_REBUILD","JOINT_OBSERVED"}:
        level=8 if code=="JOINT_OBSERVED" or ev.get("only_joint") else 6
    elif code=="STAGE_FRONTIER":level=7
    elif code=="PAGE_CONTEXT":
        e=ev["examples"][0]
        strength=int(bool(e.get("signals")))+int(bool(e.get("tags")))+int(bool(e.get("units_on_line")))
        level=7 if strength==3 else (5 if strength==2 else 3)
    elif code in {"LINEAGE_DIFFERENCE","SOURCE_ROUTE","SHARED_REVERSAL","SCALAR_INFERENCE"}:level=6
    elif code in {"JOINT_SCREEN","SCENARIO_DIRECTION","CONDITIONAL_ENDPOINTS","EMISSION_MEASURE","DRIVER_DISAGREEMENT"}:level=5
    elif code=="SHARED_CHANGE":level=5 if ev.get("reversals") else 3
    elif code in {"SCOPE_HOLD","SOURCE_MATERIAL","SAME_GRAPH"}:level=4
    return (level,strength,len(set(row["subjects"])))


def scale(obj):
    if isinstance(obj,dict):return {k:scale(v)for k,v in obj.items()}
    if isinstance(obj,list):return [scale(q)for q in obj]
    if type(obj)==float:return float(format(obj,".10g"))
    return obj


def brief(rows):
    top=rows[0]
    ev=top.get("evidence")
    if top["status"]==ERROR:return ev
    if top["code"]=="PAGE_CONTEXT":
        return {"source_keys":sorted({r['evidence']['key']for r in rows}),
                "processes":ev["process_keys"][:6],"check_in_model":ev["linked_process"],
                "source_table":ev["examples"][0]["ledger"],"registration":ev["examples"][0]["register"],"candidates":ev["examples"][:2]}
    if top["code"]=="PATH_SCOPE":
        ordered=sorted(ev["observations"],key=lambda x:(-bool(x.get("other_paths")),x.get("unit")or "",-x["amount"]))
        points=[]
        for x in ordered[:3]:
            points.append({**x,"other_paths":x.get("other_paths",[])[:1]})
        return dict(field=ev["field"],examples=points)
    if top["code"]=="SOURCE_MATERIAL":
        return dict(role=ev.get("role"),examples=[r["evidence"]["examples"][0]for r in rows[:3]])
    if top["code"]=="SHARED_CHANGE":
        return dict(driver=ev.get("driver"),denominator=ev.get("denominator"),
                    examples=[{k:r["evidence"].get(k)for k in ("change","anchor","reversals")}for r in rows[:3]])
    if isinstance(ev,list):return ev[:2]
    if isinstance(ev,dict) and len(json.dumps(ev,ensure_ascii=False))>1900:
        return {k:v[:1] if isinstance(v,list) else v for k,v in ev.items()}
    return ev


def prioritize(items,limit=8):
    grouped=defaultdict(list)
    for r in items:grouped[root(r)].append(r)
    groups=[]
    for group in grouped.values():
        members=sorted(group,key=lambda t:t["id"])
        members.sort(key=impact,reverse=True)
        exemplar=members[0]
        ids=sorted(x["id"]for x in members)
        key="Q-"+sha256(("|".join(ids)).encode())[:12]
        groups.append(dict(id=key,topic=topic(exemplar),priority=impact(exemplar),rows=members))
    groups.sort(key=lambda t:(t["rows"][0]["code"],t["id"]))
    groups.sort(key=lambda t:t['priority'], reverse=True)
    hard=[g for g in groups if g["rows"][0]["status"]==ERROR]
    candidates=[g for g in groups if g["rows"][0]["status"]!=ERROR]
    queue=hard[:]
    seen=Counter()
    # Protect topic diversity, then prefer new evidence over another very similar task.
    for cap in (1,2,len(candidates)+1):
        for g in candidates:
            if len(queue)>=limit:break
            if g in queue or seen[g["topic"]]>=cap:continue
            if cap==1 and g["priority"][0]<3:continue
            queue.append(g)
            seen[g["topic"]]+=1
    cards=[]
    index=[]
    for g in groups:
        rows=g["rows"]
        top=rows[0]
        short=brief(rows)
        subjects=sorted({p for r in rows for p in r["subjects"]})
        refs=list(dict.fromkeys(x for r in rows for x in r["references"]))
        disclose=g in queue
        index.append(dict(id=g["id"],topic=g["topic"],status=top["status"],code=top["code"],
            sent=disclose,ordinals=list(g["priority"]),contributors=[x["id"]for x in rows],
            subjects=subjects,references=refs,position=queue.index(g)+1 if disclose else None))
        if not disclose:continue
        urgent=top['status']==ERROR
        card=dict(id=g["id"],topic=g["topic"],code=top["code"],status=top["status"],
                  subjects=subjects,observation=top["observation"],verify=top["verify"],
                  references=refs if urgent else refs[:4],ref_count=len(refs),merged=len(rows))
        if short is not None:card["evidence"]=scale(short)
        if len(rows)>1:card["group_note"]="说明以代表项为例。相同核查对象已合并，保留各来源或工况之间的区别。"
        cards.append(card)
    sequence=[q["id"]for q in queue]
    cards.sort(key=lambda c:sequence.index(c["id"]))
    if len(set(sequence))!=len(sequence):raise ValueError("ambiguous feedback ids")
    if any(not t["sent"] and t["status"]==ERROR for t in index):raise ValueError("dropped conflict")
    return cards,index
