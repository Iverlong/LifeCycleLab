"""Physical stress tests for parameters tied to one original design switch.

A new independent axis selects a group of input positions. It does not change
product identity, supplier factors, observation targets or any nominal file.
"""
from itertools import product,combinations
from collections import Counter
from hashlib import sha256
import numpy as np
from .contract import canonical,require,tag,name,finite,ContractError
from .model import replay
from .polytope import Region,distance


def trials(lib,rows,groups,levels,switch,consume):
    """Enumerate a complete additional grid. The base point must remain exactly reproducible."""
    names=tuple(sorted(groups));bins=len(levels)
    require(bins==3 and len(set(levels))==bins,'expected three registered levels')
    owner={}
    for label,directions in groups.items():
        for key,order in directions.items():
            require(key in lib.parameters and key not in owner and sorted(order)==list(range(bins)),'ambiguous group')
            owner[key]=(label,order)
    record={};seen=set();failed=[];acc=sha256();points=list(product(range(bins),repeat=len(names)))
    for row in rows:
        case=row['case'];pid=row['product']
        require(case not in seen,'repeated base case');seen.add(case)
        source=lib.programs[row['program']]
        base=levels.index(row['point'][switch])
        target=record.setdefault(pid,dict(expected=0,completed=0,rejected=0))
        inputs=set()
        for node in source['nodes']:
            if node[0]!='read'or node[1]not in owner:continue
            key,position=node[1:]
            g,order=owner[key]
            require(position==order[base],'inconsistent dependence '+key)
            inputs.add(key)
        touched=[(k,names.index(owner[k][0]),[lib.parameters[k]['values'][v]for v in owner[k][1]]) for k in sorted(inputs)]
        for point in points:
            mask=sum(1<<j for j,z in enumerate(point)if z!=base)
            changes={k:value[point[i]] for k,i,value in touched if point[i]!=base}
            target['expected']+=1
            try:amounts,meters,_=replay(source,lib.parameters,changes)
            except ContractError as exc:
                require(mask!=0,'cannot reject nominal case')
                failed.append(dict(case=case,levels=list(point),error=str(exc)))
                target['rejected']+=1
                continue
            if not mask:
                require(row['meters']==meters and amounts=={t['key']:t['quantity']for t in row['terms']},'lost nominal design')
            target['completed']+=1
            acc.update(canonical([case,point,meters,amounts]))
            consume(row,point,mask,meters,amounts)
    total=len(rows)*len(points)
    require(total==sum(t['completed']for t in record.values())+len(failed),'incomplete factor grid')
    return dict(base_cases=len(rows),axes=list(names),bindings=groups,base_axis=switch,levels=list(levels),
        expected=total,valid=total-len(failed),excluded=failed,per_product=record,stream_sha256=acc.hexdigest())


class Envelope:
    """For each subset of released axes, derive the sharp minimum relaxation.

    Exact duplicate columns are collapsed with a witness. No user-assigned weights.
    The full population is recoverable by streaming all interventions, while each
    published LP has a compact independent certificate of attainability or conflict.
    """
    def __init__(self,axes,definitions):
        self.axes=tuple(sorted(axes));self.rows=definitions
        require(len(set(self.axes))==len(self.axes)>0,'ill-defined axes')
        require(len(set(z['key']for z in definitions))==len(definitions),'duplicated observable')
        self.table={};self.size=Counter()
        self.measures=tuple(name(z['key']) for z in definitions)
        self.identities={}
    def add(self,case,point,mask,values):
        require(len(values)==len(self.rows),'invalid column')
        self.size[mask]+=1
        v=tuple(finite(q) for q in values)
        if v not in self.table:
            h=tag('c',v)
            require(h not in self.identities,'duplicate code')
            self.identities[h]=v;self.table[v]=(h,{})
        entries=self.table[v][1]
        # Preserve one observed configuration for each minimal pattern of released coordinates.
        if any((m&mask)==m for m in entries):return
        for m in list(entries):
            if (m&mask)==mask:del entries[m]
        entries[mask]=[case,list(point)]
    def inspect(self,previous=None):
        result={};known={};breaks=[]
        powers=range(1<<len(self.axes))
        for allow in sorted(powers,key=lambda n:(n.bit_count(),n)):
            ids={k:min((m for m in opts if (m&allow)==m),default=None)for k,opts in self.table.values()}
            keys=sorted(k for k,m in ids.items()if m is not None)
            n=sum(v for k,v in self.size.items() if (k&allow)==k)
            require(n>=len(keys)>0,'no valid columns')
            h=sha256(canonical(keys)).hexdigest()
            axes=[v for j,v in enumerate(self.axes) if (1<<j)&allow]
            rec=result[str(allow)]=dict(free=axes,count=n,unique=len(keys),columns_sha256=h)
            if h in known:
                prior=known[h]
                # Inclusion is identical. The alternative generative witness can differ by level.
                rec['alias']=prior;raw=result[prior]
                answer=raw['answer']
            else:
                known[h]=str(allow);r=Region(keys)
                a=np.array([self.identities[k]for k in keys]).T
                for z,row in zip(self.rows,a):
                    r.interval(z['key'],row,z['low'],z['high'],normal=z['normal'],elastic=z['elastic'])
                if previous is None:
                    q=distance(r)
                    require(q['feasible'],'unrepairable structural restriction')
                    exact=r.solve()if q['value']<1.e-7 else None
                    answer=dict(repair=q,strict=exact)
                else:answer=previous[str(allow)]['answer']
                er=r.elastic();checks=[er.verify(answer['repair'],er.unit('~slack'))]
                if answer['strict']:checks.append(r.verify(answer['strict'],np.zeros(r.n)))
                else:require(answer['repair']['value']>=1.e-7,'missing exact candidate')
                rec['answer']=answer;rec['worst']=max(checks)
            rec['minimum']=answer['repair']['value']
            rec['exact']=bool(answer['strict']and answer['strict']['feasible'])
            solution=(answer['strict']if rec['exact'] else answer['repair'])['solution']
            rec['support']={k:dict(origin=self.table[self.identities[k]][1][ids[k]],values=list(self.identities[k]),amount=qty)
                               for k,qty in solution.items()if k!='~slack' and qty!=0.}
            require(all(k in rec['support']or k=='~slack'or v==0. for k,v in solution.items()),'unknown vector')
            rec['prediction']={z['key']:sum(s['values'][j]*s['amount']for s in rec['support'].values())
                         for j,z in enumerate(self.rows)}
            parents=[result[str(allow^(1<<j))]for j in range(len(self.axes))if (1<<j)&allow]
            require(all(rec['minimum']<=z['minimum']+1.e-7 for z in parents),'violation of nested release')
            if allow and rec['exact']and not any(v['exact']for v in parents):breaks.append(axes)
        if previous is not None:require(previous==result,'changed stress projection')
        return dict(physical_rows=self.rows,subsets=result,minimal_releases=breaks,
                    initial=result['0']['minimum'],expanded=result[str(max(powers))]['minimum'])
