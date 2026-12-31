"""Map the producer's native run ledger to its actual files; verify native source ports.

No directory enumerations. The only paths read are those linked from the supplied
ledger, its explicit sidecars, and local process records of its request.
"""
from __future__ import annotations
from collections import defaultdict
from pathlib import PurePosixPath
import re
import numpy as np

from .facts import ERROR, QUESTION, GAP, Insufficient, same, number, portable
from .tables import mapped, step
from .replay import verify_native
from .matrix import run_ports, condition, unique_index
from .stress import adjoint


def subpath(folder, name):
    if not isinstance(name,str) or not name or name.startswith(("/","\\")) or "\\" in name or ":" in name or ".." in name.split("/"):
        raise Insufficient("非工作区相对路径")
    return (PurePosixPath(folder)/name).as_posix()


def parse_native_index(src, cfg, method):
    paths=cfg["ports"]
    for line in mapped(src,cfg):
        r=dict(line)
        if not r.get("subject") or not r.get("scenario"):raise Insufficient("缺少对象或情景 "+r["ref"])
        r["key"]=r["subject"]+"::"+r["scenario"]
        r["method"]=method
        r["reported_ref"]=r["ref"]
        if "reported" in r and r["reported"] is None:del r["reported"]
        if "reported" in r and cfg.get("rounded_display"):r["rounding"]=step(r["reported"])
        for k,name in paths.items():
            if not name:continue
            r[k]=subpath(r["source"] if k=="request" else r["path"],name)
            portable(src.root,r[k])
        yield r


def quantity_ports(src,case,pre):
    """Verify versioned process & exchange binding for local TIDAS without overrides."""
    req=src.json(case["request"])
    folder=PurePosixPath(case["request"]).parent
    model=pre["model"]
    condition(not model.get("overrides"),"覆盖值未声明成可唯一还原的静态端口")
    used={(t["process"]["id"],t["process"]["version"]) for t in model["instances"]}
    proc={}
    for member in req["datasets"]:
        path=subpath(folder,member["file"])
        d=src.json(path)
        if "processDataSet" not in d:continue
        ds=d["processDataSet"]
        info=ds["processInformation"]["dataSetInformation"]
        version=ds["administrativeInformation"]["publicationAndOwnership"]["common:dataSetVersion"]
        key=(info["common:UUID"],version)
        if key not in used: continue
        condition(key not in proc,"同过程版本重复")
        name=info.get("name",{}).get("baseName")
        if isinstance(name,dict): name=name.get("#text")
        if not isinstance(name,str):name=None
        proc[key]=dict(name=name,ref=path,rows=ds["exchanges"]["exchange"])
    changes=[]
    nodes=[]
    matched=0
    views={(v["port"]["instanceId"],v["port"]["exchangeId"]):j for j,v in enumerate(pre["numeric"]["views"])}
    for inst in model["instances"]:
        key=(inst["process"]["id"],inst["process"]["version"])
        p=proc[key]
        pos=views[(inst["id"],inst["referenceExchangeId"])]
        raw=unique_index(p["rows"],lambda e:str(e["@dataSetInternalID"]))
        normalized=unique_index(inst["exchanges"],lambda e:str(e["id"]))
        condition(raw.keys()==normalized.keys(),"输入端口与编译结果非一一对应")
        for ix,d in normalized.items():
            rawrow=raw[ix]
            condition(not rawrow.get("referenceToVariable") and not rawrow.get("mathematicalRelations"),
                      "原始交换量需要变量求值")
            f=rawrow["referenceToFlowDataSet"]
            a=(f["@refObjectId"],f["@version"],rawrow["exchangeDirection"])
            b=(d["flow"]["id"],d["flow"]["version"],d["direction"])
            q=number(rawrow.get("resultingAmount",rawrow.get("meanAmount")))
            if a!=b or not same(q,d["amount"]):
                changes.append(dict(ref=p["ref"],exchange=ix,input=a,compiled=b,raw=q,compiled_value=d["amount"]))
            matched+=1
        nodes.append(dict(pos=pos,name=p["name"],ref=p["ref"],process=list(key),unit=pre["numeric"]["views"][pos]["unit"]))
    return dict(nodes=sorted(nodes,key=lambda x:x["pos"]),checked=matched,deltas=changes)


def run_index(j,src,config,method,method_data=None,method_ref=None):
    rows=list(parse_native_index(src,config,method))
    j.metrics["native_index_rows"]=len(rows)
    seen={}
    aliases=defaultdict(list)
    cases={}
    detailed={}
    unlinked=defaultdict(list)
    no_sens=[]
    def each():
        for c in rows:
            key=c["key"]
            if key in seen:
                j.finding("REPEATED_MODEL_KEY",QUESTION,[c["subject"]],[c["ref"],seen[key]],
                          "同一对象、情景键重复，保留各行复算记录。","核实修订标识和需交付的版本。")
                key=c["key"]=key+"::"+c["ref"]
            seen[key]=c["ref"]
            aliases[c["prepared"]].append(c)
            data=verify_native(src,j,c)
            detailed[key]=data
            cases[key]=c
            if "unknown" in data:continue
            pre=src.json(c["prepared"])
            model=pre["model"]
            if c.get("model_id"):
                actual=model.get("origin",{}).get("id")
                if actual and actual!=c["model_id"]:
                    j.finding("SOURCE_MODEL_ID",ERROR,[c["subject"]],[c["ref"],c["prepared"]+"#model/origin"],
                              "索引给出的原生模型编号与该文件的来源模型编号不同。","核对索引和实际交付版本。")
            impacts=[h for h in data.get("impacts",[]) if h["id"]+"@"+h["version"]==method]
            if len(impacts)==1:
                c["value"]=impacts[0]["amount"]
                c["impact_unit"]=impacts[0]["unit"]
            ref=pre["numeric"].get("reference") or {}
            c["basis"]=ref.get("unit")
            c["demand"]=sum(pre["numeric"]["y"])
            try:
                sens=adjoint(pre,method)
                data["adjoint"]=sens
                j.metrics["adjoints_checked"]+=1
            except (ValueError,IndexError,KeyError,ArithmeticError,np.linalg.LinAlgError):
                no_sens.append(c["ref"])
            if c.get("request"):
                try:
                    rec=quantity_ports(src,c,pre)
                    j.metrics["process_exchanges_checked"]+=rec["checked"]
                    data["from_sources"]=rec
                    for node in rec["nodes"]:
                        if "adjoint" in data:
                            k=node["pos"]
                            node.update({s:data["adjoint"][s][k] for s in ("direct","activity","intensity","contributions")})
                    if rec["deltas"]:
                        j.finding("RAW_COMPILED",QUESTION,[c["subject"]],[c["prepared"],*[x["ref"] for x in rec["deltas"]]],
                                  "原始交换量、流标识或方向与编译后不同。","核实是否来自物性单位转换或源文件不同步。",
                                  details=dict(n=len(rec["deltas"]),example=rec["deltas"][0]))
                except (ValueError,TypeError,IndexError,KeyError,OSError,ArithmeticError) as ex:
                    why=str(ex) if isinstance(ex,Insufficient) else type(ex).__name__
                    unlinked[why].append(c)
            yield c,pre
    run_ports(j,each(),method_data,method_ref)
    for k,v in unlinked.items():
        j.finding("UNRESOLVED_PORTS",GAP,[x["subject"] for x in v],[x["request"] for x in v],
                  "无法在原始过程表和数值模型间重建唯一交换量映射。","检查源目录、版本和可见字段。",details=dict(reason=k,n=len(v)))
    if no_sens:
        j.finding("SENSITIVITY_LIMIT",GAP,[],no_sens,"部分模型无可靠的局部敏感性读数。","核实矩阵规模和唯一目标轴。")
    for path,group in aliases.items():
        if len(group)>1:
            j.finding("MATRIX_ALIAS",QUESTION,[c["subject"]for c in group],[path,*[c["ref"]for c in group]],
                      "多条索引指向同一文件。","查明共享代表模型、情景复制或索引误指。")
    j.proofs["native"]=detailed
    j.proofs["cases"]=cases
    return cases
