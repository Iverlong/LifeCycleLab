"""Proof-carrying vertex cover for concentration of pairwise conclusions.

Each edge is one distinct comparison. A cover TOUCHES each comparison,
which does not mean that measuring that set resolves every unknown.
"""
from collections import defaultdict
import hashlib,json

def require(test,text):
    if not test:raise ValueError(text)
def signature(edges):
    encoded=json.dumps(sorted(edges),ensure_ascii=False,separators=(',',':')).encode()
    return hashlib.sha256(encoded).hexdigest()[:32]
def links(edges):
    neighbors=defaultdict(set)
    for u,v in edges:neighbors[u].add(v);neighbors[v].add(u)
    return neighbors
def canonical(edges):
    result=frozenset(tuple(sorted((u,v)))for u,v in edges)
    require(all(isinstance(u,str)and isinstance(v,str)and u!=v for u,v in result),'simple graph required')
    return result
def without(edges,pick):return frozenset((x,y)for x,y in edges if x not in pick and y not in pick)
def separate(neighbors):
    free=set(neighbors);portions=[]
    while free:
        queue=[min(free)];group=set()
        while queue:
            v=queue.pop()
            if v not in group:group.add(v);queue.extend(neighbors[v]-group)
        free.difference_update(group);portions.append(group)
    return portions

def solve(pairs,max_nodes=25000):
    graph=canonical(pairs);ledger={};memo={}
    def recurse(g):
        if g in memo:return memo[g]
        require(len(ledger)<max_nodes,'cover graph exceeds exhaustive budget')
        key=signature(g);adj=links(g);blocks=separate(adj)
        if not g:
            chosen=set();node=['empty']
        elif len(blocks)>1:
            chosen=set();node=['split']
            for nodes in blocks:
                sub,ref=recurse(frozenset(e for e in g if e[0]in nodes))
                chosen.update(sub);node.append(ref)
        elif len(g)*2==len(adj)*(len(adj)-1):
            chosen=set(adj)-{max(adj)};node=['complete']
        else:
            v=min(adj,key=lambda q:(len(adj[q]),q));near=adj[v]
            # A simplicial vertex has a maximum independent set including it.
            if all((near-{u})<=adj[u]for u in near):
                sub,ref=recurse(without(g,near));chosen=sub|near;node=['neighbors',v,ref]
            else:
                v=min(adj,key=lambda q:(-len(adj[q]),q));near=adj[v]
                s1,r1=recurse(without(g,{v}));s2,r2=recurse(without(g,near))
                chosen=min([s1|{v},s2|near],key=lambda s:(len(s),sorted(s)))
                node=['both',v,r1,r2]
        require(not without(g,chosen),'internal uncovered edge')
        require(ledger.setdefault(key,node)==node,'collision')
        memo[g]=(chosen,key)
        return chosen,key
    selected,root=recurse(graph)
    return dict(root=root,selected=sorted(selected),proof=ledger)

def verify(pairs,answer):
    graph=canonical(pairs);proof=answer['proof'];seen={}
    def step(g,ref):
        require(signature(g)==ref,'invalid graph binding')
        if ref in seen:return seen[ref]
        adj=links(g);node=proof[ref];method=node[0]
        if method=='empty':
            require(not g,'unproved empty graph');n=0
        elif method=='complete':
            require(g and all(len(z)==len(adj)-1 for z in adj.values()),'not complete')
            n=len(adj)-1
        elif method=='split':
            groups=separate(adj)
            require(1<len(groups)==len(node)-1,'invalid partition')
            n=sum(step(frozenset(e for e in g if set(e)<=verts),child)
                  for verts,child in zip(groups,node[1:]))
        else:
            v=node[1];require(v in adj,'nonincident vertex')
            neighbors=adj[v];remain=without(g,neighbors)
            if method=='neighbors':
                require(all(tuple(sorted((x,y)))in g for x in neighbors for y in neighbors if x!=y),'unsafe reduction')
                n=len(neighbors)+step(remain,node[2])
            else:
                require(method=='both','not a proof')
                n=min(1+step(without(g,{v}),node[2]),len(neighbors)+step(remain,node[3]))
        seen[ref]=n
        return n
    minimum=step(graph,answer['root']);chosen=set(answer['selected'])
    require(seen.keys()==proof.keys(),'unreachable proof')
    require(len(chosen)==len(answer['selected'])==minimum and all(x in chosen or y in chosen for x,y in graph),'not a minimum cover')
    return minimum

def classify(pairs):
    """Classify vertices that every minimum cover must contain, with proofs."""
    graph=canonical(pairs);minimum=solve(graph);n=verify(graph,minimum)
    adj=links(graph);records={}
    for v in minimum['selected']:
        rest=without(graph,adj[v]);answer=solve(rest)
        exclude=len(adj[v])+verify(rest,answer)
        require(exclude>=n,'inconsistent minimum')
        records[v]=dict(required=exclude>n,if_excluded=exclude,proof=answer)
    return dict(minimum=minimum,importance=records)

def check_classification(pairs,report):
    graph=canonical(pairs);adj=links(graph);n=verify(graph,report['minimum'])
    require(set(report['minimum']['selected'])==report['importance'].keys(),'missing exclusion')
    for v,record in report['importance'].items():
        rest=frozenset((x,y)for x,y in graph if x not in adj[v]and y not in adj[v])
        bound=verify(rest,record['proof'])+len(adj[v])
        require(record['if_excluded']==bound and record['required']==(bound>n),'invalid classification')
    return n
