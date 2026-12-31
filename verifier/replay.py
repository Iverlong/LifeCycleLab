"""Independent numerical reconstruction. No delivered code, cache values or internal evaluations."""
from __future__ import annotations
import math
from collections import defaultdict
import numpy as np
from scipy.sparse import csc_matrix
from scipy.sparse.linalg import splu
from .facts import ERROR, GAP, QUESTION, Insufficient, number, json_bytes, sha256, same


def _float_array(data, shape):
    m = np.asarray(data)
    if m.dtype.kind not in "iuf" or m.shape!=shape or not np.isfinite(m).all():
        raise Insufficient(f"不支持的矩阵形状、数值或稀疏编码。需要 {shape}")
    return m.astype(float,copy=False)


def native(pre, calc, *, raw_digest=None):
    """Compute (I-A)x=y, g=Bx, h=Cg. Independently test the submitted equations, not only the total."""
    n = pre["numeric"]
    p,q,r = len(n["views"]),len(n["inventoryAxes"]),len(n["methodAxes"])
    if min(p,q,r)<1 or p*p+p*q+q*r>18_000_000:
        raise Insufficient("原生矩阵为空或超过单次内存限制")
    y = _float_array(n["y"],(p,))
    a = _float_array(n["a"],(p,p))
    b = _float_array(n["b"],(q,p))
    c = _float_array(n["c"],(r,q))
    mat = np.eye(p)-a
    if p<320:
        x = np.linalg.solve(mat,y)
    else:
        x = splu(csc_matrix(mat)).solve(y)
    g, h = b @ x, c @ (b @ x)
    expected = {"x":x,"g":g,"h":h}
    submitted = {k:_float_array(calc[k],v.shape) for k,v in expected.items()}
    if not all(np.isfinite(v).all() for v in expected.values()):
        raise Insufficient("矩阵重解不稳定")
    results = []
    if raw_digest and raw_digest!=calc.get("preparedArtifactSha256"):
        results.append(("DIGEST", "结果与模型的原始字节摘要不一致", ERROR if calc.get("preparedArtifactSha256") else GAP))
    if pre.get("modelHash")!=calc.get("modelHash"):
        results.append(("BINDING","模型与结果身份摘要不符",ERROR))
    if calc.get("completeLciaScores") is not True:
        results.append(("PARTIAL","结果没有声明全部影响指标完成",GAP))
    if len({(s["id"],s["version"]) for s in n["methodAxes"]})!=r:
        results.append(("AXES","同一指标及版本的坐标出现多次",ERROR))
    if "model" in pre and "reference" in pre["model"]:
        hits=[v["port"] for v,demand in zip(n["views"],y) if demand]
        if hits!=[pre["model"]["reference"]]:
            results.append(("REFERENCE","非零需求端口与声明的单一参考口不一致，需检查是否为多重需求",QUESTION))
    checks = {}
    for k,m,key,off in [("x",a,"x",y),("g",b,"x",np.zeros(q)),("h",c,"g",np.zeros(r))]:
        ref=submitted[k]
        contrib=submitted[key]
        residual=abs((m @ contrib)+off-ref)
        scale=np.maximum(abs(ref), np.abs(m) @ abs(contrib)+abs(off))
        limit=1e-9*scale + 1e-13
        i=int(np.argmax(residual/limit))
        checks[k]=dict(max_abs_delta=float(np.max(abs(expected[k]-ref))),
                       row=i,local_limit=float(limit[i]),residual=float(residual[i]))
        if residual[i]>limit[i]:
            results.append(("EQUATION_"+k.upper(),f"{k} 第 {i+1} 行残差 {residual[i]:.8g} 超过数值容差 {limit[i]:.5g}",ERROR))
        elif not np.allclose(expected[k],ref,rtol=1e-7,atol=1e-10):
            results.append(("CONDITION_"+k.upper(),f"已报 {k} 通过局部等式检验，但与独立求解结果不同，可能存在病态性",QUESTION))
    scores=[]
    for i,axis in enumerate(n["methodAxes"]):
        intensity = c[i] @ b
        con = intensity*x
        scores.append(dict(id=axis["id"],version=axis["version"],unit=axis["unit"],amount=float(h[i]),
                           stored=float(submitted["h"][i]), contribution_sum=float(math.fsum(con)),
                           nonzero_columns=int(np.count_nonzero(con))))
    return dict(checks=checks,impacts=scores,issues=results,n=p)


def verify_native(source, journal, item):
    prep, result = item["prepared"], item["result"]
    refs=[prep,result]
    uid=[item["subject"]]
    key=item.get("key",prep)
    try:
        raw=source.read(prep)
        pre=json_bytes(raw)
        data=native(pre,source.json(result),raw_digest=sha256(raw))
        for code,message,state in data.pop("issues"):
            journal.finding("NATIVE_"+code,state,uid,refs,message,
                            "按同一需求口、过程版本和单位核对输入、活动量、基本流及指标结果。")
        if item.get("lcia"):
            refs.append(item["lcia"])
            lc=source.json(item["lcia"])
            table=lc if isinstance(lc,list) else lc["items"]
            by_key=defaultdict(list)
            for row in table:
                by_key[row["id"],row["version"],row["unit"]].append(number(row["amount"]))
            for row in data["impacts"]:
                ix=row["id"],row["version"],row["unit"]
                if len(by_key[ix])!=1:
                    journal.finding("NATIVE_EXPORT_AXIS",QUESTION,uid,refs,
                                    "导出表的指标版本或单位无法唯一对应原生计算轴。","查明是否按约定选择了部分指标。",details={"axis":ix})
                elif not same(by_key[ix][0],row["stored"]):
                    journal.finding("NATIVE_EXPORT_NUMBER",ERROR,uid,refs,
                                    "同一指标、版本及单位在导出表和原始结果中数值不符。","核对导出所读取的运行目录及数值精度。",
                                    details={"axis":ix,"export":by_key[ix][0],"result":row["stored"]})
        if item.get("method"):
            ix=[h for h in data["impacts"] if h["id"]+"@"+h["version"]==item["method"]]
            if len(ix)!=1:
                journal.finding("NATIVE_METHOD",ERROR,uid,refs,"请求指标及版本未唯一出现在实际结果中。","回查 task 和方法轴。")
            elif "reported" in item and not same(ix[0]["stored"],item["reported"],abs_tol=item.get("rounding",1e-10)):
                journal.finding("TABLE_RESULT",ERROR,uid,refs+[item["reported_ref"]],
                                "对应的报表值与原生结果不符。","核对参考量、四舍五入位数和场景。",
                                details={"export":number(item["reported"]),"native":ix[0]["stored"]})
        journal.metrics["native_replayed"]+=1
        return data
    except (ValueError,IndexError,KeyError,TypeError,ArithmeticError,OSError,RuntimeError,np.linalg.LinAlgError) as exc:
        journal.finding("NATIVE_NOT_REPLAYABLE",GAP,uid,refs,
                        "不能独立核对完整数值链。","确认配套矩阵、求解结果、导出格式和需求的唯一性。",
                        details={"case":key,"error_type":type(exc).__name__})
        return {"unknown":type(exc).__name__}
