"""Evidence, unit identities and immutable file locations. No enterprise policy here."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path, PurePosixPath
from core.contract import convert, digest, INDEX

ERROR = "proven_error"
QUESTION = "review"
GAP = "unknown"


class Insufficient(ValueError):
    """The check has no defensible conclusion in the expressed coordinates."""


def compact(x):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(x or "")).casefold())


def number(x):
    if isinstance(x, bool) or x is None or isinstance(x,(dict, list)):
        raise Insufficient("缺少确定数值")
    try:
        v = float(x)
    except (ValueError, TypeError, OverflowError) as exc:
        raise Insufficient("不支持的数字表示") from exc
    if not math.isfinite(v):
        raise Insufficient("非有限数")
    return v


def same(a, b, abs_tol=1e-10, rel_tol=1e-7):
    return math.isclose(number(a), number(b), abs_tol=abs_tol, rel_tol=rel_tol)


def unique(pairs):
    d = {}
    for k, val in pairs:
        if k in d:
            raise Insufficient("重复键 " + str(k))
        d[k] = val
    return d


def json_bytes(raw):
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique,
                      parse_constant=lambda _: number(None))


def portable(root, name):
    rel = PurePosixPath(name)
    if not name or "\\" in name or ":" in name or rel.is_absolute() or ".." in rel.parts or rel.as_posix()!=name:
        raise Insufficient("引用须是交付内的规范相对路径")
    p = root
    for part in rel.parts:
        p = p / part
        if p.is_symlink() or (hasattr(p,"is_junction") and p.is_junction()):
            raise Insufficient("拒绝链接目录或文件")
    if not p.resolve().is_relative_to(root):
        raise Insufficient("引用越界")
    return p


def sha256(raw):
    return hashlib.sha256(raw).hexdigest()


class Source:
    """An allow-list for explicit data reads. Only selected files are parsed."""
    def __init__(self, root):
        self.root = Path(root).resolve(strict=True)
        self.files = {}

    def read(self, name):
        p = portable(self.root, name)
        if p.suffix.lower() not in (".csv",".tsv",".json",".jsonl",".md",".txt",".yaml",".yml"):
            raise Insufficient("未授权的输入类型")
        if p.stat().st_size > 128*1024*1024:
            raise Insufficient("单个源文件超过读取上限")
        raw = p.read_bytes()
        if self.files.setdefault(name, sha256(raw))!=sha256(raw):
            raise Insufficient("校验期间原始文件发生变化")
        return raw

    def pin_document(self, name):
        p=portable(self.root,name)
        if p.suffix.lower() not in (".pdf",".csv",".tsv",".yaml",".yml",".json",".txt",".md"):
            raise Insufficient("未授权的摘要文件类型")
        with p.open("rb") as stream:
            h=hashlib.file_digest(stream,"sha256").hexdigest()
        if self.files.setdefault(name,h)!=h:
            raise Insufficient("原件摘要发生变化")
        return h

    def json(self, name):
        return json_bytes(self.read(name))

    def rows(self, name, delimiter=None):
        body = self.read(name).decode("utf-8-sig")
        stream = csv.DictReader(io.StringIO(body, newline=""), delimiter=delimiter or ("\t" if name.endswith(".tsv") else ","))
        if not stream.fieldnames or len(set(stream.fieldnames))!=len(stream.fieldnames):
            raise Insufficient("表头不明确 " + name)
        for r in stream:
            if None in r or None in r.values():
                raise Insufficient("单元格数目不符 " + name)
            yield name + "#line=" + str(stream.line_num), r

    def verify(self):
        for name, value in self.files.items():
            with portable(self.root,name).open("rb") as stream:
                if hashlib.file_digest(stream,"sha256").hexdigest()!=value:
                    raise Insufficient("输入变化 " + name)


class Journal:
    """Keep observations and questions distinct. A diagnostic is never a grade."""
    def __init__(self):
        self.findings = []
        self.metrics = Counter()
        self._ids = set()
        self.proofs = {}

    def finding(self, code, status, affected, refs, fact, check, *, details=None):
        refs = sorted(set(str(r) for r in refs if r))
        affected = sorted(set(str(i) for i in affected if i))
        if status not in (ERROR, QUESTION, GAP) or not refs or not code or not fact or not check:
            raise ValueError("incomplete finding")
        data = dict(code=code, status=status, subjects=affected, references=refs,
                    observation=fact, verify=check)
        if details is not None:
            data["evidence"] = details
        key = "V-" + digest(data)[:12]
        if key not in self._ids:
            self.findings.append(dict(id=key, **data))
            self._ids.add(key)
        return key

    def findings_for(self, source, revision):
        source.verify()
        items = sorted(self.findings, key=lambda x: ((ERROR,QUESTION,GAP).index(x["status"]),x["code"],x["id"]))
        return {
            "schema":"lcl-feedback/1", "version":revision, "effect":"advisory",
            "use":"逐项回查对应原件，再决定采纳、反驳或保留未知。程序未核实的取值不能当成现场事实。命中数量不表示科学质量。",
            "states":{ERROR:"可重现的内部矛盾，仅限明示约束",QUESTION:"条件反例或需解释的疑点",GAP:"无法由已提供材料判定"},
            "input_digests":dict(sorted(source.files.items())), "coverage":dict(self.metrics),
            "counts":dict(Counter(x['status'] for x in items)), "findings":items,
        }


ALIASES = {"毫升":"mL","ml":"mL","升":"L","l":"L","立方米":"m3","千克":"kg","公斤":"kg","克":"g",
           "吨":"t","毫克":"mg","千瓦时":"kWh","度电":"kWh","兆瓦时":"MWh","千焦":"kJ","兆焦":"MJ",
           "吨公里":"tkm","吨千米":"tkm","t·km":"tkm","平方米":"m2"}
QUANTITIES = {k.lower():k for k in INDEX if k not in ("mL","MWh","MJ","GJ","kJ","kWh","mg","g","kg","t","m","h","min","km","m2","m3")}
QUANTITIES.update({"kwh":"kWh","mj":"MJ","kj":"kJ","gj":"GJ","mwh":"MWh"})


def unit(u):
    raw = unicodedata.normalize("NFKC",str(u or "")).strip()
    if raw in INDEX:
        return raw
    if raw in ALIASES:
        return ALIASES[raw]
    if raw in ("mWh","ML","mJ","Mg"):
        raise Insufficient("大小写改变物理量级")
    if raw.lower() in QUANTITIES:
        return QUANTITIES[raw.lower()]
    raise Insufficient("未知单位 " + raw)


def as_unit(q, u, v):
    if u == "1" and v == "1":
        return number(q)
    left, right = unit(u), unit(v)
    if INDEX[left][0]!=INDEX[right][0]:
        raise Insufficient("跨量纲需独立换算依据")
    return convert(number(q),left,right)
