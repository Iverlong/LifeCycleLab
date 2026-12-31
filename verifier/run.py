"""Read-only replay and feedback entry. Never import production or evaluation code."""
from __future__ import annotations
from pathlib import Path
import argparse
import hashlib
import json
import os
import platform
import sys
import time
from collections import Counter
from datetime import datetime, timezone

from .bundle import run_index
from .coupling import analyze_joint, portfolio
from .facts import Source, Journal, Insufficient, json_bytes, sha256, GAP, QUESTION
from .linked import Rows, bind_cases
from .meaning import connect, residuals
from .profiles import trace_profiles
from .robustness import examine
from .tables import document


def source_book():
    root=Path(__file__).resolve().parent.parent
    files=sorted((root/"verifier").glob("*.py"))+[root/"core"/f for f in
             ("__init__.py","contract.py","challenge.py","polytope.py")]
    return {f.relative_to(root).as_posix():sha256(f.read_bytes()) for f in files if f.is_file()}


def version(data):
    return sha256(json.dumps(data,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode())


def verify(src,cfg):
    if cfg.get("schema")!="lcl-map/1":raise Insufficient("未声明兼容的字段映射")
    j=Journal()
    method=cfg["method"]
    mref=cfg.get("factors")
    table=src.json(mref) if mref else None
    cases=run_index(j,src,cfg['index'],method,table,mref)
    j.metrics["target_reconstructed"]=sum("value" in r for r in cases.values())
    if not cases:raise Insufficient("空原生模型索引")
    if cfg.get("inventory") and cfg.get("cases") and cfg.get("processes") and cfg.get("products") and cfg.get("catalog"):
        rows=Rows(j)
        inv,proc=bind_cases(j,src,cfg,cases,rows,method,table)
        base={k:t for k,t in cases.items() if t["scenario"]==cfg.get("base") and "value" in t}
        subjects=[x["subject"] for x in base.values()]
        if len(set(subjects))!=len(subjects):raise Insufficient("同产品有多个基准键")
        if not base:raise Insufficient("未匹配任何基准工况")
        products,cat,scope,comparison=connect(j,src,cfg,cases,base,inv,proc,rows)
        j.proofs["declared_dispositions"]=products
        j.proofs["ambit"]=dict(by_status=dict(Counter(str(v.get("status")) for v in products.values())),
                               comparison_criteria=comparison,
                               limited="同类别、披露状态、参考单位和净量只提供数值对照键。不能由此推认功能完全等效。")
        trace_profiles(j,src,cases,base,cat,scope,comparison)
        residuals(j,base)
        from .citations import ledger_checks
        ledger_checks(j,src,cfg,cases,inv,proc,rows)
        examine(j,src,cfg,cases,base,products,comparison,rows)
        from .appendices import inspect
        inspect(j,src,cfg,base,products,cat,rows)
        from .dependencies import rank_by_removal, shared_parameter_tests
        rank_by_removal(j)
        shared_parameter_tests(j,cases)
        rows.emit()
    else:
        j.finding("NUMERICAL_SCOPE",GAP,[],[cfg["index"]["path"]],
                  "本次只获准复核原生数值。","缺少目录、清单、过程或产品结果映射，不能推断产品或企业覆盖。")
    if cfg.get("joint"):
        data=document(src,cfg["joint"])
        analyze_joint(j,data["blocks"])
    if cfg.get("affine"):
        data=document(src,cfg["affine"])
        portfolio(j,data["vectors"],data["factors"])
    return j


def stamp():
    return datetime.now(timezone.utc).isoformat()


def save(p,data):
    with p.open("x",encoding="utf8",newline="\n") as f:
        json.dump(data,f,indent=2,ensure_ascii=False,allow_nan=False)
        f.write("\n")


def run(root,mapping,out):
    t0=time.perf_counter()
    cpu=time.process_time()
    t1=stamp()
    src=Source(root)
    mpath=Path(mapping).resolve(strict=True)
    data=mpath.read_bytes()
    cfg=json_bytes(data)
    dest=Path(out).resolve()
    if dest.is_relative_to(src.root) or src.root.is_relative_to(dest) or dest.exists():
        raise Insufficient("输出必须是输入以外的全新目录")
    software=source_book()
    rev=version(dict(files=software,mapping=sha256(data)))
    j=verify(src,cfg)
    feedback=j.findings_for(src,rev)
    complete=feedback.pop("input_digests")
    if j.proofs.get("priority"):
        feedback["evidence_priorities"]=dict(
            reading="逐对象撤去一个参数的所有单项扰动后，剩余试算跨度缩小最多的参数组及其百分比。另列单次最大变化及相对基准百分比。只用于排序回查，不表示概率、真实区间或可加总效应。",
            observations=j.proofs["priority"])
    if j.proofs.get("linked_scenarios"):
        feedback["conditional_replay"]=[dict(parameter=x["parameter"],value=x["tested_value"],label=x["identity"],
            denominator=x["unit"],joint_overlap=x["overlap"],members=len(x["samples"]),refs=x["source"],
            consistent_if_shared=x["compatible"]) for x in j.proofs["linked_scenarios"]]
    feedback["source_manifest"]=dict(files=len(complete),canonical_sha256=version(complete))
    feedback["limits"]=["只使用交付中明确的表、连接与文字。来源键、口径与数值吻合不证明外部原件真实，未读取外部原档或运行交付脚本。",
                        "所有引用以当前工作区为根。#line=N 为数据所在物理行末，#/... 为对象路径，数组从零计。重名过程或同名情景的共同使用只作条件检验。",
                        "未提供的密度、零值、分配、概率或系统边界不能由此程序补全。对现有定性解释或已注明限制，请保留有据的处理。"]
    if data!=mpath.read_bytes() or source_book()!=software:raise Insufficient("程序或字段映射中途发生变化")
    dest.mkdir(parents=True,exist_ok=False)
    save(dest/"inputs.json",complete)
    save(dest/"checks.json",j.proofs)
    save(dest/"feedback.json",feedback)
    save(dest/"source.json",software)
    (dest/"mapping.json").write_bytes(data)
    receipt=dict(start=t1,finish=stamp(),elapsed_seconds=time.perf_counter()-t0,cpu_seconds=time.process_time()-cpu,
                 independent_model_calls=0,version=rev,python=sys.version,platform=platform.platform(),
                 intervention_cpu_only=True,inputs=len(complete),files={p.name:sha256(p.read_bytes())for p in sorted(dest.iterdir())},
                 counts=feedback["counts"],coverage=feedback["coverage"])
    save(dest/"receipt.json",receipt)
    return receipt


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=Path)
    p.add_argument("--map",dest="mapping",required=True,type=Path)
    p.add_argument("--out",dest="out",required=True,type=Path)
    args=p.parse_args()
    res=run(args.root,args.mapping,args.out)
    print(json.dumps({k:res[k]for k in ("version","inputs","counts","coverage","elapsed_seconds")},ensure_ascii=False,indent=2))


if __name__=="__main__":main()
