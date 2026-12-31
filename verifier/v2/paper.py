"""Read the text layer of expressly released pages, without looking up URLs."""
from __future__ import annotations
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit
import shutil
import re
import subprocess
import unicodedata
from ..facts import portable, Insufficient, sha256
from ..tables import mapped


def physical_pages(locator):
    # Exclude financial/report pagination, footnotes and page numbers from other documents.
    text=unicodedata.normalize("NFKC",str(locator or ""))
    seen=set()
    for m in re.finditer(r"(?i)(?<![A-Za-z])PDF\s*(?:第\s*|pp?\.?\s*)?(\d[\d ,、，~至–\-—]*)(?:页|\b(?=[;；]|$))",text):
        segment=m[0]
        if "页" not in segment and not re.search(r"(?i)PDF\s*pp?\.?",segment):continue
        for p in re.split("[,、，]",m[1]):
            match=re.fullmatch(r"\s*(\d{1,4})(?:\s*[-–—~至]\s*(\d{1,4}))?\s*",p)
            if not match:continue
            a,b=int(match[1]),int(match[2] or match[1])
            if 0<a<=b<=a+50:seen.update(range(a,b+1))
    for m in re.finditer(r"(?i)(?<![A-Za-z])PDF\s*第?\d{1,4}\s*页\s*第?\d+\s*行((?:[、,]\s*第?\d{1,4}\s*页\s*第?\d+\s*行)+)",text):
        seen.update(int(x) for x in re.findall(r"(\d{1,4})\s*页",m[1]) if int(x))
    return sorted(seen)


def eligible(source,record,policy):
    if not (policy.get("local_public_only") is True and policy.get("require_physical_pages") is True):
        return "missing_permission"
    name=record.get("local") or ""
    if not name or not name.casefold().endswith(".pdf"):return "not_a_local_pdf"
    if PurePosixPath(name).parent.as_posix() not in set(policy.get("folders",[])):
        return "outside_authorized_folder"
    if re.search(r"不[得许]|禁[止用]|未获授权|不开放|私有|拒绝|受限|仅.{0,3}摘要|机密|保密|禁止解析|deny|private|internal.only|restricted|hash.only|confidential|no.extract",
                 record.get("access") or "",re.I):
        return "restricted"
    try:
        url=urlsplit(record.get("url") or "")
        if url.scheme not in ("http","https") or not url.hostname or url.username or url.password:return "no_public_locator"
        p=portable(source.root,name)
        if p.stat().st_size>128*1024*1024:return "size_limit"
        if not record.get("sha") or source.pin_document(name)!=record["sha"].casefold():return "unverified_hash"
    except (OSError,ValueError):
        return "invalid_locator_or_file"
    return None


def read_page(data,tool,n):
    try:
        result=subprocess.run([tool,"-enc","UTF-8","-layout","-f",str(n),"-l",str(n),"-","-"],
                              input=data,capture_output=True,timeout=25,check=False)
        if result.returncode or len(result.stdout)>2**21:return ""
        return result.stdout.decode("utf-8-sig").replace("\r\n","\n").strip("\f\n")
    except (OSError,UnicodeError,subprocess.TimeoutExpired):return ""


def pull(source,cfg,extract=read_page):
    """No OCR or best-guess page offsets. Do not retain source text in an output artifact."""
    if not cfg.get("receipts") or not cfg.get("document_policy"):return
    tool=shutil.which("pdftotext")
    cache={}
    for rec in mapped(source,cfg["receipts"]):
        key=rec["id"]
        reason=eligible(source,rec,cfg["document_policy"])
        item=dict(id=key,ref=rec["ref"],status=reason,pages=[],unreadable=[])
        if reason:
            yield item,{}
            continue
        pages=physical_pages(rec.get("locator"))
        item["requested"]=pages
        if not pages or len(pages)>128 or not tool:
            item["status"]="missing_page" if not pages else ("limit" if len(pages)>128 else "reader_unavailable")
            yield item,{}
            continue
        name=rec["local"]
        raw=portable(source.root,name).read_bytes()
        if sha256(raw)!=rec["sha"].lower():raise Insufficient("文档在读取时发生变化")
        item.update(path=name,sha=sha256(raw))
        available={}
        for page in pages:
            key=(item["sha"],page)
            if key not in cache:cache[key]=extract(raw,tool,page)
            text=cache[key]
            if not text.strip():
                item["unreadable"].append(page)
                continue
            available[page]=text
            item["pages"].append(dict(page=page,text_sha256=sha256(text.encode("utf8")),lines=len(text.splitlines())))
        item["status"]="read" if available and not item["unreadable"] else "partial" if available else "unreadable"
        yield item,available
