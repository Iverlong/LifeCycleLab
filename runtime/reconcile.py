"""Reconstruct the process graph and arrays from the raw exchange ports.
This code never calls the model builder, the solver, or its provider grouping function.
"""
from hashlib import sha256
import json,math
import numpy as np
from core.contract import require,digest

CARRIER='08a91e70-3ddc-11dd-923d-0050c2490048'


def readback(folder,model,*,providers=None):
    raw=(folder/'prepared.json').read_bytes()
    doc=json.loads(raw);answer=json.loads((folder/'result.json').read_bytes())
    lcia=json.loads((folder/'calc_lcia.json').read_bytes())
    require(sha256(raw).hexdigest()==answer['preparedArtifactSha256'],'unbound prepared model')
    require(all(doc[k]==answer[k]for k in ('modelHash','inputHash','calculationContractRef')),'identity changed')
    net=doc['model'];numbers=doc['numeric']
    require(not net['cutoffs'] and not net['overrides'] and not doc['coverage'] and not answer['coverage'],'unresolved cutoff')
    require(answer['completeLciaScores'] and answer['maxResidual']<1.e-9,'incomplete result')
    require(len(numbers['methodAxes'])==len(lcia['items'])==1,'method mismatch')
    method=numbers['methodAxes'][0];reported=lcia['items'][0]
    require(method['id']==model['indicator']and method['unit']=='kg CO2 Equivalents' and
            all(reported[k]==method[k]for k in ('id','version','unit')),'wrong method')
    slots={v['port']['instanceId']:i for i,v in enumerate(numbers['views'])}
    axes={v['flow']['id']:i for i,v in enumerate(numbers['inventoryAxes'])}
    n=len(slots);m=len(axes)
    require(n==len(numbers['views'])==len(net['instances'])and m==len(numbers['inventoryAxes']),'slot alias')
    ref=net['reference']['instanceId']
    require(numbers['reference']['unit']==model['unit'] and numbers['reference']['port']==net['reference'],'functional unit')
    a=np.zeros((n,n));b=np.zeros((m,n));c=np.zeros((1,m));y=np.zeros(n);y[slots[ref]]=1.
    ports={};sinks=set();used=set();cf={};legs=set()
    for node in net['instances']:
        k=node['id'];j=slots[k];view=numbers['views'][j]
        for q in node['exchanges']:
            key=(k,q['id']);require(key not in ports,'duplicate exchange')
            ports[key]=q
            if q['kind']=='Elementary flow':
                f=q['flow']['id'];i=axes[f];axis=numbers['inventoryAxes'][i]
                require(q['direction']==axis['direction']=='Output' and q['unit']==axis['unit']=='kg'
                     and q['flow']==axis['flow'],'elementary direction, identity or unit')
                b[i,j]+=q['amount']
            elif q['direction']=='Input':sinks.add(key)
            else:
                require(view['flow']==q['flow']and view['unit']==q['unit']and view['pivot']==q['amount']==1.
                        and q['id']==node['referenceExchangeId']==view['port']['exchangeId'],'invalid reference')
        if providers is not None:
            identity=(node['process']['id'],node['process']['version'])
            signature=digest(node['exchanges'])
            require(providers.setdefault(identity,signature)==signature,'conflicting process version')
    for link in net['connections']:
        x,z=[(link[k]['instanceId'],link[k]['exchangeId'])for k in ('supplier','consumer')]
        require(z in sinks and z not in used and ports[x]['flow']==ports[z]['flow'] and ports[x]['unit']==ports[z]['unit']
             and ports[x]['direction']=='Output','incomplete port link')
        used.add(z);a[slots[x[0]],slots[z[0]]]+=ports[z]['amount']
        legs.add((x[0],z[0]))
    require(used==sinks,'orphan inputs')
    # Check exchange identity against the declared stage-to-source incidence, independent of the model builder.
    sources=sorted(model['coefficients']);stages=sorted(model['stages'])
    lookup={k:str(i+2) for i,k in enumerate(sources)}
    operations={k:str(i+len(sources)+2)for i,k in enumerate(stages)}
    require(len(sources)+len(stages)+1==n and ref=='1','wrong process count')
    ar=np.zeros_like(a);br=np.zeros_like(b)
    for j in operations.values():ar[slots[j],slots[ref]]=1.
    recipe={};physical={};carrier=0.
    for t in model['terms']:
        f=t['source'];supplier=lookup[f];j=slots[supplier]
        ar[j,slots[operations[t['group']]]]+=t['quantity']
        require(numbers['views'][j]['unit']==t['unit'],'purchase unit')
        gases=t.get('gases')
        if not gases:
            carrier+=t['factor']*t['quantity']
            gases=[dict(id=CARRIER,kg=t['factor'],cf=1.)]
        else:
            for gas in gases:
                fid=gas['id'];physical[fid]=physical.get(fid,0.)+gas['kg']*t['quantity']
        require(recipe.setdefault(f,gases)==gases,'competing supplier intensities')
        for gas in gases:
            row=gas['id'];i=axes[row]
            require(cf.setdefault(row,gas['cf'])==gas['cf'],'inconsistent characterization')
            br[i,j]=gas['kg'];c[0,i]=gas['cf']
    require(set(cf)==set(axes),'unexplained inventory axis')
    # Only two upstream levels are admitted by this driver.
    x=y+a@y+a@(a@y)
    g=b@x;h=c@g
    def compare(left,right):
        l=np.asarray(left);r=np.asarray(right)
        require(l.shape==r.shape and np.allclose(l,r,atol=1.e-12,rtol=1.e-10),'numerical replay mismatch')
        return float(np.max(abs(l-r)))
    residual=max(compare(a,ar),compare(b,br),compare(x,y+a@x),
        *(compare(matrix,numbers[key]) for key,matrix in [('a',a),('b',b),('c',c),('y',y)]),
        *(compare(matrix,answer[key]) for key,matrix in [('x',x),('g',g),('h',h)]),
        compare(h,[reported['amount']]),compare(h,[model['impact']]),
        compare(h,[carrier+math.fsum(v*cf[k]for k,v in physical.items())]))
    return dict(links=len(used),suppliers=len(sources),operations=len(stages),
            max_residual=residual,precharacterized=carrier,elementary_kg=physical,
            native=float(h[0]),prepared=answer['preparedArtifactSha256'])

