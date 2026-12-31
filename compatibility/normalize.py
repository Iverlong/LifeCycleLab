"""Translate structural differences in three-file enterprise snapshots outside production.

Only the context copy may change. Preserve every input byte in the source. A catalog
snapshot is a timestamp, never evidence that any item was made in that year.
"""
import argparse
import copy
import csv
import datetime as dt
import hashlib
import io
import json
from pathlib import Path
import re
import tempfile
import yaml

SCHEMA = "enterprise-format/1"
CONTEXT = "enterprise-context.yaml"
CATALOG = "catalog.csv"
INDEX = "evidence/shared-evidence-index.yaml"
FILES = (CONTEXT, CATALOG, INDEX)
DIGEST_SLOTS = {
    CATALOG: ("catalog", "catalog_summary"),
    INDEX: ("evidence_index", "shared_evidence_index"),
}
MUTABLE = frozenset(("reference_year", "blind_policy", "frozen_files", "context_hash"))


class FormatError(ValueError):
    """Input would require an undocumented interpretation or a change of facts."""


def require(ok, reason):
    if not ok:
        raise FormatError(reason)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, allow_nan=False,
                      separators=(",", ":"), default=iso).encode("utf-8")


def iso(value):
    if isinstance(value, dt.date):
        return value.isoformat()
    raise TypeError(type(value).__name__)


def context_hash(info):
    return "sha256:" + sha(json_bytes({k: v for k, v in info.items() if k != "context_hash"}))


class StrictLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        self.flatten_mapping(node)
        keys = [self.construct_object(key, deep=deep) for key, _ in node.value]
        require(all(isinstance(k, str) for k in keys), "Non-string YAML key")
        require(len(keys) == len(set(keys)), "Duplicate YAML key")
        return super().construct_mapping(node, deep=deep)


def decode(data):
    doc = yaml.load(data.decode("utf-8-sig"), Loader=StrictLoader)
    require(isinstance(doc, dict), "Expected YAML mapping")
    return doc


def rows_of(blob):
    reader = csv.DictReader(io.StringIO(blob.decode("utf-8-sig"), newline=""))
    require(reader.fieldnames and len(set(reader.fieldnames)) == len(reader.fieldnames),
            "Duplicate or missing header")
    rows = list(reader)
    require(rows and all(None not in r and None not in r.values() for r in rows), "Malformed catalog")
    return rows


def present(v):
    return v is not None and str(v).strip() != ""


def full_year(v):
    value = str(v).strip()
    require(re.fullmatch(r"[1-9][0-9]{3}", value), "Not an explicit four-digit year")
    return value


def single(values, reason):
    require(len(set(values)) == 1, reason)
    return values[0]


def annual_period(value):
    """Parse only explicit single fiscal/calendar years, never a first-digit guess."""
    if isinstance(value, dict):
        start = value.get("start")
        end = value.get("end")
        year = full_year(str(start)[:4])
        require(str(start) == year + "-01-01" and str(end) == year + "-12-31",
                "Period is not a complete calendar year")
        return year
    text = str(value).strip()
    parts = re.split(r"[,，;；。]\s*(?:辅以|另参|另附|补充参考|supplemented by)\s*", text,
                     flags=re.I, maxsplit=1)
    primary = parts[0].strip()
    m = re.fullmatch(r"(?:(?:FY|报告期|基准年|参考年|基期|基准期)\s*[:：]?\s*)?"
                     r"([1-9][0-9]{3})\s*(?:年|年度|财年|完整财年)?", primary, re.I)
    require(m, "Primary period not unambiguously annual")
    return full_year(m[1])


def period(info, index, rows):
    years = [r.get("reference_year") for r in rows]
    explicit = {k: full_year(info[k]) for k in ("reference_year", "base_year", "reporting_year")
                if present(info.get(k))}
    declared = {k: annual_period(info[k]) for k in ("reference_period", "reporting_period")
                if present(info.get(k))}
    if explicit:
        ref = single(list(explicit.values()), "Conflicting year aliases")
        source = next(iter(explicit))
        mode = "explicit"
    elif all(map(present, years)):
        ref = single([full_year(v) for v in years], "Conflicting catalog years")
        source = "catalog.reference_year"
        mode = "catalog_unanimous"
    else:
        if declared:
            ref = single(list(declared.values()), "Conflicting periods")
            source = next(iter(declared))
            mode = "stated_annual_period"
        else:
            dates = {k: str(info[k]).strip() for k in ("as_of", "snapshot_date")
                     if present(info.get(k))}
            require(dates, "Unknown period. No acquisition or publication year fallback.")
            date = single(list(dates.values()), "Conflicting snapshot dates")
            require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date), "Unknown snapshot date")
            ref = full_year(dt.date.fromisoformat(date).year)
            source = next(iter(dates))
            mode = "snapshot_only"
    require(all(v == ref for v in declared.values()), "Annual period conflicts with reference year")
    require(all(full_year(v) == ref for v in [*years, index.get("reference_year")] if present(v)),
            "Conflict with row or index reference year")
    if mode == "snapshot_only":
        require(not any(present(r.get(k)) for k in ("year_basis", "year_status") for r in rows),
                "Snapshot cannot stand in for row-level year statements")
    return dict(year=ref, basis=mode, field=source, raw=info.get(source),
                year_is_snapshot_only=mode == "snapshot_only", inferred_row_years=0)


def policy(value):
    if value is None or isinstance(value, dict):
        return value
    require(isinstance(value, str), "Unsupported policy type")
    # Do not manufacture a permission or treat free-text restrictions as inactive.
    # Dates, specific embargoes or answer identifiers require structured rules.
    require(not re.search(r"[0-9０-９]|[〇零一二三四五六七八九]{4}年|禁用|不许|不得|"
                          r"屏蔽|排除|禁止|仅限|截止于|封锁|不晚于|hold.?out|"
                          r"blocked|denied|exclude|before|not after|blacklist|deny|https?://", value, re.I),
            "Policy may contain unstructured restrictions. Structured authority required.")
    return {"text": value}


def existing_digests(info, blobs):
    result = {}
    raw = info.get("frozen_files", {})
    require(isinstance(raw, dict), "Invalid digest registry")
    require(isinstance(info.get("frozen_inputs", {}), dict), "Invalid digest aliases")
    for path, slot_names in DIGEST_SLOTS.items():
        known = []
        for key in ("frozen_files", "frozen_inputs"):
            reg = info.get(key)
            if isinstance(reg, dict) and present(reg.get(path)):
                known.append((key + "/" + path, reg[path]))
        for name in slot_names:
            doc = info.get(name)
            if isinstance(doc, dict) and doc.get("path", doc.get("file")) == path and present(doc.get("sha256")):
                known.append((name + ".sha256", doc["sha256"]))
        for source, value in known:
            require(str(value).removeprefix("sha256:") == sha(blobs[path]), "Digest mismatch in " + source)
        if known:
            result[path] = known[0]
    return result


def unpack(folder):
    work = Path(folder).resolve(strict=True)
    result = {}
    for rel in FILES:
        path = work / rel
        require(path.is_file() and path.resolve(strict=True) == path and not path.is_symlink(),
                "Expected regular file in the source folder")
        result[rel] = path.read_bytes()
    return result


def manifest(blobs):
    return {rel: sha(blobs[rel]) for rel in FILES}


def convert(blobs):
    require(set(blobs) == set(FILES), "Expected exactly the three input files")
    before = decode(blobs[CONTEXT])
    require(before.get("context_hash") == context_hash(before), "Original context seal invalid")
    index = decode(blobs[INDEX])
    rows = rows_of(blobs[CATALOG])
    require(before.get("enterprise_id"), "Missing enterprise ID")
    for key in ("enterprise_id", "context_revision"):
        if key in index:
            require(str(index[key]) == str(before.get(key)), "Inconsistent " + key)
    require(index.get("blind_policy") is None or isinstance(index["blind_policy"], dict),
            "Index policy cannot be changed")
    year = period(before, index, rows)
    known = existing_digests(before, blobs)
    after = copy.deepcopy(before)
    why = {}
    if not present(before.get("reference_year")):
        after["reference_year"] = year["year"]
        why["reference_year"] = year["basis"] + "/" + year["field"]
    if isinstance(before.get("blind_policy"), str):
        require(before.get("blind_mode") is False, "Text policy requires explicit non-blind status")
        require(all(str(v.get("blind_mode", "false")).lower() == "false" for v in [*rows, index]),
                "Text policy incompatible with blind requests")
        why["blind_policy"] = "Preserve verbatim as text. No permission, cutoff or option added."
    if "blind_policy" in before:
        after["blind_policy"] = policy(before["blind_policy"])
    for path, (src, val) in known.items():
        if not present(after.get("frozen_files", {}).get(path)):
            after.setdefault("frozen_files", {})[path] = val
            why.setdefault("frozen_files", {})[path] = src
    result = dict(blobs)
    if after != before:
        after["context_hash"] = context_hash(after)
        why["context_hash"] = "Derived copy only. Upstream revision unchanged."
        result[CONTEXT] = yaml.safe_dump(after, allow_unicode=True, sort_keys=False,
                                          width=4096).encode("utf-8")
    check = decode(result[CONTEXT])
    require(check == after and json_bytes(check) == json_bytes(after), "Loss during serialization")
    require(check["context_hash"] == context_hash(check), "Copy seal invalid")
    changes = {k: dict(existed=k in before, before=before.get(k), after=after[k], reason=why[k])
               for k in sorted(after) if k not in before or before[k] != after[k]}
    require(set(before) <= set(after) and set(changes) <= MUTABLE, "Unexpected edit")
    require(all(result[k] == blobs[k] for k in FILES[1:]), "Catalog or index changed")
    receipt = dict(schema=SCHEMA, implementation=sha(Path(__file__).read_bytes()),
                   original=manifest(blobs), normalized=manifest(result), period=year,
                   context_revision=before.get("context_revision"), rows=len(rows),
                   unchanged_bytes=list(FILES[1:]), changes=changes,
                   blind_mode=before.get("blind_mode"), cutoff_date=before.get("cutoff_date"),
                   external_checks="Verify all applicable policy lists separately before use.",
                   restrictions="No reference year supplies evidence of annual production, sales, "
                                "recipe, or attribution. Source permissions unchanged.")
    return result, receipt


def create_copy(source, target):
    root = Path(source).resolve(strict=True)
    dest = Path(target).resolve()
    require(not dest.is_relative_to(root) and not dest.exists(), "Use a new target outside source")
    source_files = unpack(root)
    result, receipt = convert(source_files)
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".translating-", dir=dest.parent) as tmp:
        staged = Path(tmp) / "delivery"
        for key, data in result.items():
            path = staged / "inputs" / key
            path.parent.mkdir(exist_ok=True, parents=True)
            with path.open("xb") as fp:
                fp.write(data)
        require(unpack(staged / "inputs") == result and unpack(root) == source_files, "Input drift")
        receipt["at"] = dt.datetime.now(dt.timezone.utc).isoformat()
        with (staged / "receipt.json").open("xb") as fp:
            fp.write(json.dumps(receipt, indent=2, ensure_ascii=False, default=iso,
                                allow_nan=False).encode("utf-8") + b"\n")
        require(not dest.exists(), "Target already occupied")
        staged.rename(dest)
    return receipt


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("target", type=Path)
    args = ap.parse_args()
    receipt = create_copy(args.source, args.target)
    print(json.dumps({k: receipt[k] for k in ("schema", "rows", "period", "implementation")},
                     ensure_ascii=False, default=iso))
