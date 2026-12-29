"""Lossless de-duplication of expression graphs, not of scenarios or evidence.
A reader can rebuild every activity amount from the stored program plus its bindings.
"""
from core.contract import tag,require,digest
from core.model import dependencies,replay
from collections import defaultdict
from math import fsum,isclose


def pack_rules(lib):
    patterns={};links={};consequence={}
    for key,rule in sorted(lib.programs.items()):
        nodes=[];bindings=[]
        for instruction in rule['nodes']:
            if instruction[0]=='read':
                nodes.append(['read',len(bindings)])
                bindings.append(instruction[1:])
            else:nodes.append(instruction)
        pattern=dict(rule,nodes=nodes)
        code=tag('rule',pattern)
        links[key]=[code,bindings]
        if code in patterns:
            require(patterns[code]==pattern,'pattern conflict')
            continue
        patterns[code]=pattern
        synthetic=[['read',op[1],0] if op[0]=='read'else op for op in nodes]
        consequence[code]={str(i):sorted(v)for (i,j),v in dependencies(dict(pattern,nodes=synthetic)).items()}
    return dict(patterns=patterns,bindings=links,dependencies=consequence,
       convention='bindings[program]给出模板ID和输入顺序。read,i取bindings中第i个[变量键,档号]。档号从0起，values依次为低、中、高。其他节点按顺序计算，num为常数，二元运算按左右节点编号引用，^为幂。flows和meters给出结果节点，balances两端必须相等。dependencies按输入位置列出可达输出。')


def expand(data,key):
    code,bind=data['bindings'][key];t=data['patterns'][code]
    rule=dict(t,nodes=[['read',*bind[z[1]]]if z[0]=='read'else z for z in t['nodes']])
    require(key==tag('p',rule),'damaged program key')
    return rule


def compress_cases(cases,lib,rules):
    out={};signatures={}
    for c in cases:
        prog=c['program']
        rule=expand(rules,prog)
        require(rule==lib.programs[prog],'program loss')
        qty,meters,balances=replay(rule,lib.parameters)
        require(qty=={v['key']:v['quantity']for v in c['terms']} and c['meters']==meters and balances==c['balances'],
                'case mismatch')
        ckey=c['case']
        rows=out[ckey]={k:c[k]for k in ['product','unit','point','program','reference','technology','vector','inventory',
                                        'equivalent','equivalent_unit','impact','intensity']}
        code=tag('result',qty,meters,balances,c['services'])
        view=dict(quantities=qty,meters=meters,balances=balances,services=c['services'])
        require(signatures.setdefault(code,view)==view,'activity signature conflict')
        rows['result']=code
    return out,signatures


def replay_rows(rules,rows,states,params,factors):
    projections={};seen=set()
    for k,v in rows.items():
        key=v['program']
        p=expand(rules,key)
        qty,meters,balance=replay(p,params)
        expected=states[v['result']]
        require(expected['quantities']==qty and expected['meters']==meters and expected['balances']==balance,
                   'unreproducible case '+k)
        kpi=defaultdict(list);inputs=defaultdict(list);d=[]
        for code,q in sorted(qty.items()):
            t=p['flows'][code];source=t['source'];intensity=factors[source]['values'][1]
            kpi[t['service']].append(q*intensity)
            inputs[source].append(q)
            d.append([source,factors[source]['unit'],q,intensity,t['group'],t['service'],code])
        values={n:fsum(z)for n,z in kpi.items()}
        require(values==expected['services']and isclose(fsum(values.values()),v['impact'],rel_tol=1.e-11),
                'service total')
        require(tag('m',v['product'],v['point'])==k and digest(d+[v['unit']])==v['vector'],'vector fingerprint')
        inv=digest([v['unit'],[(s,fsum(q),factors[s]['unit'])for s,q in sorted(inputs.items())]])
        require(inv==v['inventory'],'inventory fingerprint')
        require(isclose(v['impact']/v['equivalent'],v['intensity'],rel_tol=1.e-12),'output conversion')
        projections[k]=v['impact'];seen.add(v['result'])
    require(seen==set(states),'detached result')
    return dict(cases=len(rows),unique_results=len(seen),proof=digest(projections))

