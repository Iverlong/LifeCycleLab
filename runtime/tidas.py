"""Offline hybrid EF 3.1 climate graph. Physical releases and pre-scored
burdens use disjoint providers. The CO2 row is a bookkeeping carrier at
pre-scored providers, so only the climate total may be interpreted."""

import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
from datetime import datetime,timezone
from hashlib import sha256
from tempfile import TemporaryDirectory
from uuid import NAMESPACE_URL, uuid5


METHOD_ID = "6209b35f-9447-40b5-b68c-a1099e3674a0"
METHOD_VERSION = "01.00.000"
# Local TianGong flow_factors.json.gz, OUTPUT, EF 3.1 climate total, CF = 1.
_CARRIER = "08a91e70-3ddc-11dd-923d-0050c2490048"
_CARRIER_VERSION = "03.00.004"
_VERSION = "00.00.002"
_NOTE = "预表征气候因子，kg CO2e。CO2 仅作单位表征系数载体，非实测排放或完整多气体清单。"
_FILES = ("prepared.json", "result.json", "calc_lcia.json")


def _uid(kind, *identity):
    encoded = json.dumps(identity, sort_keys=True,ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    return str(uuid5(NAMESPACE_URL, "LifeCycleLab/graph/" + kind + "/" + encoded))


def _ref(kind, uid):
    version = _VERSIONS.get(uid,_VERSION)
    return {"@type": kind + " data set", "@refObjectId": uid, "@version": version}


def _description(label):
    return [{"@xml:lang": "zh", "#text": label}]

_VERSIONS = {_CARRIER:_CARRIER_VERSION}


def ports(case):
    """One supplier per intensity definition, connected to each consuming stage once."""
    grouped={}
    for v in case['terms']:
        src=v['source'];unit=v['unit']
        spec=dict(source=src,unit=unit,factor=v['factor'],label=v.get('provider_label',src))
        if v.get('gases'):spec['gases']=v['gases']
        row=grouped.setdefault(src,dict(spec=spec,legs={}))
        if row['spec']!=spec:raise ValueError('unstable provider '+src)
        row['legs'].setdefault(v['group'],{})[v['key']]=v['quantity']
    out=[]
    for src,v in sorted(grouped.items()):
        spec=v['spec']
        totals={k:math.fsum(xs.values())for k,xs in sorted(v['legs'].items())}
        out.append(dict(**spec,flow_id=_uid('supply',src,spec['unit'],spec['label']),
                        totals=totals,legs=v['legs']))
    return out


def _request(case):
    """Build the exact numerical TIDAS closure without any remote lookups."""
    product, unit = case["product"], case["unit"]
    if case.get("indicator")!=METHOD_ID:raise ValueError("Different native method required")
    docs = []
    elementary = {_CARRIER:'CO₂（化石）。仅在预表征供应过程作为当量载体'}
    for t in case['terms']:
        for f in t.get('gases',[]):
            elementary[f['id']]=f['name']
            if _VERSIONS.setdefault(f['id'],f['version'])!=f['version']:
                raise ValueError('Mixed elementary flow versions')

    def add(kind, uid, label, pivot):
        info = "flowProperties" if kind == "flowProperty" else kind
        body = {
            info + "Information": {
                "dataSetInformation": {
                    "common:UUID": uid, "name": {"baseName": _description(label)}
                },
                "quantitativeReference": pivot,
            },
            "administrativeInformation": {"publicationAndOwnership": {
                "common:dataSetVersion": _VERSIONS.get(uid,_VERSION)
            }},
        }
        docs.append({"content": {kind + "DataSet": body}})
        return body

    # Every input amount and factor already share the same reference unit.
    # Explicit local units prevent implicit kg, energy or volume conversions.
    for name in sorted({unit, "kg"} | {term["unit"] for term in case["terms"]}):
        gid = _uid("unit", name)
        group = add("unitGroup", gid, name, {"referenceToReferenceUnit": "0"})
        group["units"] = {"unit": [{"@dataSetInternalID": "0", "name": name, "meanValue": "1"}]}
        add("flowProperty", _uid("property", name), name,
            {"referenceToReferenceUnitGroup": _ref("unit group", gid)})

    def flow(fid, label, name):
        row = add("flow", fid, label, {"referenceToReferenceFlowProperty": "0"})
        row["flowProperties"] = {"flowProperty": {
            "@dataSetInternalID": "0", "meanValue": "1",
            "referenceToFlowPropertyDataSet": _ref("flow property", _uid("property", name)),
        }}
        category = "Elementary flow" if fid in elementary else "Product flow"
        row["modellingAndValidation"] = {"LCIMethod": {"typeOfDataSet": category}}

    def exchange(index, fid, amount=1, direction="Output"):
        return {
            "@dataSetInternalID": str(index), "exchangeDirection": direction,
            "referenceToFlowDataSet": _ref("flow", fid),
            "meanAmount": str(amount), "resultingAmount": str(amount),
        }

    def process(index, pid, label, exchanges, links):
        row = add("process", pid, label, {"@type": "Reference flow(s)", "referenceToReferenceFlow": "0"})
        row["exchanges"] = {"exchange": exchanges}
        return {
            "@dataSetInternalID": str(index), "@multiplicationFactor": "1",
            "referenceToProcess": _ref("process", pid),
            "connections": {"outputExchange": links},
        }

    for uid, desc in sorted(elementary.items()):
        flow(uid,desc,"kg")
    output = _uid("product", product, unit)
    flow(output, product, unit)
    inputs = [exchange(0, output)]
    providers = []
    groups=sorted({t['group'] for t in case['terms']})
    supplies=ports(case)
    slots={g:len(supplies)+2+j for j,g in enumerate(groups)}
    targets={g:[] for g in groups}
    def links_to(fid,number):
        link={"@flowUUID":fid,"@version":_VERSION}
        return [{**link,"downstreamProcess":{"@id":str(number),**link}}]
    for index, term in enumerate(supplies, 1):
        label=term['label']
        fid=term['flow_id']
        flow(fid,label,term['unit'])
        links=[]
        for g,qty in term['totals'].items():
            target=targets[g]
            target.append(exchange(len(target)+1,fid,qty,"Input"))
            links.extend(links_to(fid,slots[g]))
        burdens=[]
        if 'gases' in term:
            for gas in term['gases']:
                burdens.append(exchange(len(burdens)+1,gas['id'],gas['kg']))
            mark="（分气体）"
        else:
            burden=exchange(1,_CARRIER,term['factor'])
            burden["generalComment"]=_description(_NOTE)
            burdens.append(burden)
            mark="（预表征）"
        pid=_uid("provider",fid,term['source'],mark,burdens)
        providers.append(process(index+1,pid,label+mark,[exchange(0,fid),*burdens],links))
    for i,g in enumerate(groups,1):
        fid=_uid('service',g,product,unit)
        flow(fid,g+'（每功能单位）',unit)
        inputs.append(exchange(i,fid))
        inputs[-1]['exchangeDirection']='Input'
        exchanges=[exchange(0,fid)]+targets[g]
        providers.append(process(slots[g],_uid('operation',g,exchanges),g,exchanges,links_to(fid,1)))
    root = process(1, _uid("root", inputs), product, inputs, [])
    instances = [root, *providers]
    model = add("lifeCycleModel", _uid("model", instances), product, {"referenceToReferenceProcess": 1})
    model["lifeCycleModelInformation"]["technology"] = {"processes": {"processInstance": instances}}
    # Use the engine defaults for small cases and request the exact document /
    # instance capacity when more than 63 upstream suppliers are present.
    limits = {}
    for name, needed, default in (("maxInstances", len(instances), 64),
                                 ("maxViews", len(instances), 128),
                                 ("maxDocuments", len(docs), 512)):
        if needed > default:
            limits[name] = needed
    return dict(model=docs.pop(), datasets=docs, methods=[{"id": METHOD_ID, "version": METHOD_VERSION}],
                amount=1, allowRemoteLookup=False, limits=limits)


def _validate(cases):
    seen = set()
    for case in cases:
        key = case["case"]
        if (not re.fullmatch(r"[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,127}", key) or key.endswith(".")
                or key.casefold() in seen or Path(key).is_reserved()):
            raise ValueError(f"Unsafe or duplicate case ID: {key!r}")
        seen.add(key.casefold())
        terms = case["terms"]
        if not case["product"] or not isinstance(case["unit"],str) or not case["unit"].strip() or not terms:
            raise ValueError(f"{key}: missing product, invalid functional unit or empty terms")
        if len(terms) != len({t["key"] for t in terms}):
            raise ValueError(f"{key}: duplicate term key")
        for term in terms:
            if "gases" in term:
                flows=term['gases']
                if (not flows or len({f['id'] for f in flows})!=len(flows) or
                    any(f['kg']<=0 or f['cf']<=0 for f in flows) or
                    not math.isclose(math.fsum(f["kg"]*f["cf"] for f in flows),term['factor'],rel_tol=1e-12)):
                    raise ValueError('Gas sum '+term['key'])
            for field in ("key", "unit", "label","source","group"):
                if not isinstance(term[field], str) or not term[field].strip():
                    raise ValueError(f"{key}: invalid {field}")
            for field in ("quantity", "factor"):
                value = term[field]
                if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                    raise ValueError(f"{key}/{term['key']}: invalid {field}")


def _runtime():
    """Locate the installed @tiangong-lca/cli adapters from PATH or an explicit package path."""
    override = os.environ.get("TIANGONG_CLI_PACKAGE")
    executable = shutil.which("tiangong-lca")
    candidates = [Path(override)] if override else []
    if executable:
        bin_dir = Path(executable).parent
        for base in (bin_dir.parent, bin_dir / "node_modules", bin_dir.parent / "lib/node_modules"):
            candidates.append(base / "@tiangong-lca/cli")
    for package in candidates:
        adapters = package / "dist/src/adapters"
        if (adapters / "model-calculation.js").is_file():
            # The Windows offline installation bundles a matching Node distribution.
            bundled = package.parents[3] / "node-v24.19.0-win-x64/node.exe" if len(package.parents) > 3 else None
            node = bundled if bundled and bundled.is_file() else shutil.which("node")
            if node:
                return [str(node), str(Path(__file__).with_name("native_batch.mjs")), str(adapters.resolve())]
    raise RuntimeError("Install Node and TianGong LCA CLI 0.4.7 or set TIANGONG_CLI_PACKAGE")


def request_bytes(case):
    return json.dumps(_request(case),ensure_ascii=False,allow_nan=False,separators=(',',':')).encode()


def solve_many(cases, root, *, receipt=None):
    """Solve cases and publish three evaluator-ready native files under root/<case>."""
    _validate(cases)
    if not cases:
        return {}
    command = _runtime()
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=True)
    scores = {}
    with TemporaryDirectory(dir=root, prefix=".tg-") as tmp:
        stage = Path(tmp)
        captured={}
        for i, case in enumerate(cases):
            path = stage / f"{i}.json"
            payload=request_bytes(case)
            path.write_bytes(payload)
            captured[case["case"]]=sha256(payload).hexdigest()
        start=datetime.now(timezone.utc)
        result = subprocess.run([*command, str(stage), str(len(cases))], capture_output=True,
                                encoding="utf-8", timeout=600)
        finish=datetime.now(timezone.utc)
        if result.returncode:
            raise RuntimeError(f"TianGong batch failed: {result.stderr.strip()}")
        for i, case in enumerate(cases):
            folder = stage / str(i)
            lcia = json.loads((folder / "calc_lcia.json").read_bytes())
            axis, = lcia["items"]
            total = axis["amount"]
            expected = math.fsum(t["quantity"] * t["factor"] for t in case["terms"])
            if (axis["id"] != METHOD_ID or axis["version"] != METHOD_VERSION
                    or axis["unit"] != "kg CO2 Equivalents"
                    or not math.isfinite(total) or total <= 0
                    or not math.isclose(total, expected, rel_tol=1e-10)):
                raise ValueError(f"{case['case']}: unexpected EF 3.1 result {axis}, expected {expected}")
            scores[case["case"]] = float(total)
        # Preserve native bytes, including the prepared-artifact hash binding.
        for i, case in enumerate(cases):
            destination = root / case["case"]
            if destination.resolve().parent != root:
                raise ValueError(f"Unexpected output path for {case['case']}")
            destination.mkdir(exist_ok=True)
            for name in _FILES:
                os.replace(stage / str(i) / name, destination / name)
    if receipt is not None:
        receipt.update(start=start.isoformat(),end=finish.isoformat(),count=len(cases),order=list(captured),
            request_sha256=captured,returncode=result.returncode,backend='local/TianGong',
            driver_sha256=sha256(Path(command[1]).read_bytes()).hexdigest(),
            invocation=['node','native_batch.mjs','<cli-adapters>','<input-folder>',str(len(cases))])
    return scores
