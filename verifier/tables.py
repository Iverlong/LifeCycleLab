"""Small declarative adapters. File selection and names stay outside the checks."""
from __future__ import annotations
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import PurePosixPath
import re
import yaml

from .facts import number, Insufficient, compact, portable


def at_field(row, path):
    parts=[path] if isinstance(path,str) else path
    value=row
    for k in parts:
        if isinstance(value,dict) and k in value:
            value=value[k]
        elif isinstance(value,list) and isinstance(k,int) and 0<=k<len(value):
            value=value[k]
        else:
            raise Insufficient("没有可定位列或键 "+str(k))
    return value


def step(value):
    """Outward HALF of the last written decimal. Use only on a rounded display column."""
    try:
        dec=Decimal(str(value))
        if not dec.is_finite():raise Insufficient("非有限显示值")
        return number(Decimal("0.5").scaleb(dec.as_tuple().exponent))
    except (InvalidOperation,OverflowError) as ex:
        raise Insufficient("精度不明") from ex


def path_from_fields(template, d):
    def resolve(m):
        key=m.group(1)
        t=str(at_field(d,key))
        if not t or t in (".","..") or re.search(r"[/\\:{}#]",t):
            raise Insufficient("不可用于路径的字段 "+key)
        return t
    x=re.sub(r"\{([a-zA-Z_][a-zA-Z_0-9]*)\}",resolve,template)
    if "{" in x or "}" in x:raise Insufficient("模板必须是简单字段名")
    return x


class UniqueMapping(yaml.SafeLoader):
    def construct_mapping(self,node,deep=False):
        values=super().construct_mapping(node,deep)
        if len(node.value)!=len(values):
            raise Insufficient("YAML 出现重复键或不明确的合并")
        return values


def document(src,name):
    if name.lower().endswith((".yaml",".yml")):
        return yaml.load(src.read(name).decode("utf-8-sig"),Loader=UniqueMapping)
    return src.json(name)


def entries(src,spec):
    """Yield (path+location, original record) without losing zeroes or guessing missing data."""
    path=spec["path"]
    ext=PurePosixPath(path).suffix.lower()
    if ext in (".csv",".tsv"):
        yield from src.rows(path,spec.get("delimiter"))
        return
    if ext==".jsonl":
        from .facts import json_bytes
        for line,row in enumerate(src.read(path).splitlines(),1):
            if row.strip():yield path+"#line="+str(line),json_bytes(row)
        return
    parts=spec.get("items",[])
    if not isinstance(parts,list):raise Insufficient("items 须为路径数组")
    seq=at_field(document(src,path),parts)
    if not isinstance(seq,list):
        raise Insufficient("没有显式的行数组")
    for i,r in enumerate(seq):
        yield path+"#/"+"/".join(str(t).replace("~","~0").replace("/","~1") for t in [*parts,i]),r


def mapped(src,spec):
    """Only source-column renaming and explicit units / keys. Original rows remain pinned."""
    for loc,row in entries(src,spec):
        rec={}
        for target,col in spec["fields"].items():
            v=at_field(row,col)
            rec[target]=None if v in (None,"") else v
        for key,template in spec.get("paths",{}).items():
            path=path_from_fields(template,rec)
            portable(src.root,path)
            rec[key]=path
        if "ref" in rec:raise Insufficient("ref 是保留的来源定位")
        rec["ref"]=loc
        yield rec


def keyed(rows,keys):
    by=defaultdict(list)
    for rec in rows:
        k=tuple(rec[x] for x in keys)
        if any(t is None for t in k): raise Insufficient("缺少联合键 "+rec["ref"])
        by[k].append(rec)
    dup=[str(k) for k,v in by.items() if len(v)>1]
    if dup: raise Insufficient("重复键 "+str(dup[:3]))
    return {k:v[0] for k,v in by.items()}


def catalog(src,spec):
    out=[]
    for r in mapped(src,spec):
        if not r.get("subject"):raise Insufficient("目录空标识 "+r["ref"])
        if r.get("sources") and isinstance(r['sources'],str):
            r['sources']=[k.strip() for k in r["sources"].split(spec.get("separator","|")) if k.strip()]
        out.append(r)
    return out


def registry(src,spec):
    table={}
    for loc,row in entries(src,spec):
        k=at_field(row,spec["key"])
        if k in table or not k:raise Insufficient("索引键不唯一或为空")
        rights=dict(row.get("rights") or {})
        out=dict(ref=loc,compute=rights.get("compute"),rights=rights)
        for alias,col in spec.get("allow",{}).items():
            raw=at_field(row,col)
            out["allowed_"+alias]=raw if isinstance(raw,list) else [raw] if raw else []
        table[k]=out
    return table


def period_rules(src,spec):
    """Inventory constraints exactly as declared. Never use money, capacity or count as mass."""
    if not spec:return []
    from .facts import unit
    results=[]
    for ref,r in entries(src,spec):
        measure=None
        try: measure=unit(r.get("unit"))
        except Insufficient: pass
        d=dict(ref=ref,id=r.get("constraint_id"),period=str(r.get("period") or "") or None,
               raw_unit=r.get("unit"),canonical=measure,rule=r.get("rule"),members=[],
               raw_keys=sorted(r),allocation_permission=r.get("allocation_allowed"))
        for k in spec.get("by_category",[]):
            if isinstance(r.get(k),dict):
                d["members"].extend(dict(key=name,value=q,measure=k) for name,q in r[k].items())
        results.append(d)
    return results
