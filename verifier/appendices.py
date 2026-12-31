"""Optional closure of declared links, source receipts, spans and conditional additions."""
from collections import Counter,defaultdict
from .facts import GAP, ERROR, QUESTION, number, same, Insufficient
from .tables import mapped, keyed


def inspect(j,src,cfg,base,products,roster,rows):
    by_pid={x["subject"]:x for x in base.values()}
    if cfg.get("receipts") and cfg.get("links"):
        book={k[0]:t for k,t in keyed(mapped(src,cfg["receipts"]),["id"]).items()}
        declared=defaultdict(list)
        for l in mapped(src,cfg['links']):
            sid=l["source"]
            pid=l["subject"]
            if sid not in book or pid not in roster:
                rows.flag("CITATION_GRAPH",l,[l["ref"]],"member or source",pid,sid,GAP)
            declared[pid,l["scenario"],l["process"],sid].append(l["ref"])
            j.metrics["source_link_rows"]+=1
        pinned={}
        for sid,info in book.items():
            name=info.get("local")
            if not name:
                j.metrics["registry_rows_without_local_file"]+=1
                continue
            try:
                if name not in pinned:pinned[name]=src.pin_document(name)
            except (OSError,Insufficient):
                j.finding("SOURCE_NOT_LOCAL",GAP,[],[info["ref"]],"登记的本地原件无法定位或未获准使用。",
                          "核对副本及访问边界，不把记录当作原件。",details=dict(key=sid))
                continue
            if info.get("sha"):
                j.metrics["receipt_hash_rows"]+=1
                if info["sha"].casefold()!=pinned[name]:
                    j.finding("SOURCE_HASH",ERROR,[],[info["ref"],name],"本地文件与登记 SHA-256 不同。",
                              "回查实际使用版本及取得记录。",details=dict(key=sid,actual=pinned[name],expected=info["sha"]))
        j.metrics["source_register_rows"]=len(book)
        j.metrics["local_distinct_receipts"]=len(pinned)
        j.proofs['source_hashes']=pinned
        missing=[]
        for sid,uses in j.proofs.get('evidence_bindings',{}).get('source_uses',{}).items():
            for u in uses:
                ix=u["subject"],u["scenario"],u["process"],sid
                if ix not in declared:missing.append(u)
                else:j.metrics["process_links_reconciled"]+=1
        if missing:
            j.finding("LINEAGE_DIFFERENCE",QUESTION,[t["subject"]for t in missing],[t["location"]for t in missing],
                      "过程表中的部分来源未在独立来源连接表按同一对象、情景、过程定位。",
                      "检查通配声明、跨情景作用域及别名。",details=dict(count=len(missing),examples=missing[:3]))
    if cfg.get("coverage"):
        for t in mapped(src,cfg["coverage"]):
            pid=t["subject"]
            if pid not in products or pid not in roster:
                rows.flag("COVERAGE_ORIGIN",t,[t["ref"]],"subject",pid,None,GAP)
                continue
            p=products[pid]
            rows.eq("STATUS_DIFFERENCE",t,[p["ref"],t["ref"]],"status",p["status"],t["status"],numeric=False,status=QUESTION)
            if t.get("period") and roster[pid].get("period"):
                rows.eq("PERIOD_DIFFERENCE",t,[roster[pid]["ref"],t["ref"]],"period",
                        t["period"],roster[pid]["period"],numeric=False,status=QUESTION)
            j.metrics["coverage_entries"]+=1
    if cfg.get("ranges"):
        table=j.proofs.get("sensitivity",{}).get("observations",{})
        for t in mapped(src,cfg["ranges"]):
            pid=t["subject"]
            b=by_pid.get(pid)
            if not b or not table.get(pid):
                rows.flag("RANGE_UNKNOWN",t,[t["ref"]],"subject",pid,None,GAP)
                continue
            rows.eq("RANGE_REFERENCE",t,[t["ref"],b["ref"]],"base",t["base"],b["value"])
            for name,fn in (("lower",min),("upper",max)):
                extreme=fn(table[pid],key=lambda x:x["value"])
                rows.eq("RANGE_EXTREME",t,[t["ref"],extreme["ref"]],name,t[name],extreme["value"],status=QUESTION)
            j.metrics["range_entries"]+=1
    for spec in cfg.get("addition",[]):
        for t in mapped(src,spec):
            if t.get("base") is None or t.get("increment") is None or t.get("sum") is None:
                j.metrics["conditional_rows_unknown"]+=1
                continue
            p=products.get(t["subject"])
            if p and spec.get("baseline"):
                rows.eq("CONDITIONAL_START",t,[t["ref"],p["ref"]],"start",t["base"],p[spec["baseline"]])
            rows.eq("CONDITIONAL_TOTAL",t,[t["ref"]],"total",t["sum"],number(t["base"])+number(t["increment"]))
            j.metrics["conditional_subtotals"]+=1
    for spec in cfg.get("anchored_tests",[]):
        for t in mapped(src,spec):
            if t["subject"] in by_pid:
                b=by_pid[t["subject"]]
                rows.eq("AUXILIARY_START",t,[t["ref"],b["ref"]],"base",t["base"],b["value"])
                j.metrics["auxiliary_anchors"]+=1
