"""Versioned wrapper over the unchanged numerical engine. No imports from a benchmark."""
from __future__ import annotations
from pathlib import Path
from collections import Counter
import json
import platform
import shutil
import sys
import time

from ..facts import Source, Insufficient, json_bytes, sha256, ERROR, QUESTION, GAP
from ..run import verify, source_book, save, version, stamp
from . import VERSION, alignment, hybrid, inventory, screen, stages
from .priorities import prioritize


def code():
    here=Path(__file__).parent.resolve()
    base=here.parents[1]
    result=source_book()
    for p in sorted(here.glob("*.py")):
        result[p.relative_to(base).as_posix()]=sha256(p.read_bytes())
    return result


def reader():
    name=shutil.which("pdftotext")
    return sha256(Path(name).read_bytes())if name else None


def analyze(src,cfg,revision):
    j=verify(src,cfg)
    originals=[x["id"]for x in j.findings]
    inventory.check_inventory(j,src,cfg)
    alignment.align(j,src,cfg)
    # Contradictions in a source run have priority over derivative counterfactuals.
    if not any(t["status"]==ERROR for t in j.findings):
        hybrid.run(j,src,cfg)
        screen.run(j,cfg)
        stages.run(j,src,cfg)
    else:
        j.proofs["joint_not_run"]="unresolved_conflicts"
    raw=j.findings_for(src,revision)
    complete=raw.pop("input_digests")
    cards,index=prioritize(raw["findings"])
    feedback=dict(schema="lcl-feedback/2",version=revision,effect="advisory",
         use="这是一份有限的复核建议。请自行选择调查顺序并保留自主查漏。只对编号项作简要处置，允许反驳、合并说明或保留未知。示例是核查起点，不能替代原件或自行推导。",
         states=raw["states"],counts=dict(Counter(x["status"]for x in cards)),findings=cards,
         limits=["原件只查登记且获准的本地公开文件及所注明物理页。页内行号指 pdftotext -layout 输出，需核对图表、段落及脚注。数字相同不证明是同一物理量，未列入摘录不代表未计入模型。",
                 "清单映射只识别明示绑定。条件构造、加性筛查和已给出的工况必须分别解释。变化方向只对同一参考量、指定假设和已计边界成立。没有访问受限库、运行生产脚本或从目录条目推算年度总量。",
                 "引用相对工作区。#line 为物理行末，#page 与 line 均从 1 起，JSON 数组从零起。示例数值最多保留十位有效数字。未列事项不表示已通过。"])
    proofs=dict(evidence=j.proofs,baseline_ids=originals,raw=raw,selection=index)
    return feedback,proofs,complete


def run(root,mapping,out):
    start=stamp()
    begin=time.perf_counter()
    cpu=time.process_time()
    src=Source(root)
    mpath=Path(mapping).resolve(strict=True)
    data=mpath.read_bytes()
    cfg=json_bytes(data)
    out=Path(out).resolve()
    if out.exists() or out.is_relative_to(src.root) or src.root.is_relative_to(out):
        raise Insufficient("输出必须是工作区以外的全新目录")
    book=code()
    extract=reader()
    rev=version(dict(files=book,mapping=sha256(data),reader=extract,policy=VERSION))
    feedback,proofs,inputs=analyze(src,cfg,rev)
    if mpath.read_bytes()!=data or book!=code() or extract!=reader():raise Insufficient("运行时配置变化")
    out.mkdir(parents=True,exist_ok=False)
    for k,obj in (("feedback",feedback),("checks",proofs),("inputs",inputs),("source",book)):
        save(out/(k+".json"),obj)
    with (out/"mapping.json").open("xb")as stream:stream.write(data)
    files={p.name:sha256(p.read_bytes())for p in sorted(out.iterdir())}
    rec=dict(start=start,finish=stamp(),elapsed_seconds=time.perf_counter()-begin,
          cpu_seconds=time.process_time()-cpu,version=rev,software=VERSION,reader=extract,
          files=files,inputs=len(inputs),counts=feedback["counts"],raw=proofs["raw"]["counts"],
          legacy=len(proofs["baseline_ids"]),groups=len(proofs["selection"]),coverage=proofs["raw"]["coverage"],
          model_calls=0,python=sys.version,platform=platform.platform())
    save(out/"receipt.json",rec)
    return rec


def main():
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("--map",dest="mapping",type=Path,required=True)
    parser.add_argument("--out",type=Path,required=True)
    a=parser.parse_args()
    res=run(a.root,a.mapping,a.out)
    print(json.dumps({k:res[k]for k in ["version","start","finish","raw","groups","counts","elapsed_seconds"]},ensure_ascii=False))
