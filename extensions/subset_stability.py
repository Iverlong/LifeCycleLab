"""Exact minimal failure and retention sets for an arbitrary finite deletion experiment.

Bit j is 1 when input family j is removed. Failures need not be monotone.
A retention guarantee is universally quantified over deletions of the other
families, including the empty deletion. This module never selects observations.
"""


def universe(names, limit=16):
    names=tuple(names)
    if any(not isinstance(t,str) or not t or t!=t.strip() for t in names):
        raise ValueError('expected named groups')
    if len(names)!=len(set(names)) or len(names)>limit:
        raise ValueError('duplicate or excessive number of groups')
    return tuple(tuple(t for i,t in enumerate(names) if m>>i & 1)
                 for m in range(1<<len(names)))


def frontier(changed):
    """Use the subset OR transform. Do not drop failures hidden by cancellation."""
    a=tuple(changed)
    n=len(a)
    if not n or n&(n-1) or any(type(x) is not bool for x in a) or a[0]:
        raise ValueError('expected complete Boolean cube with an unchanged control')
    full=n-1
    any_bad=list(a)
    for i in range(full.bit_length()):
        bit=1<<i
        for k in range(n):
            if k & bit:
                any_bad[k] |= any_bad[k ^ bit]
    def steps(k):
        while k:
            z=k & -k
            yield z
            k-=z
    cuts=[];protect=[]
    for m in range(n):
        if a[m] and all(not any_bad[m^b] for b in steps(m)):
            cuts.append(m)
        # All deletions disjoint from the retained set must pass.
        if not any_bad[full^m] and all(any_bad[(full^m)|b] for b in steps(m)):
            protect.append(m)
    return dict(cuts=cuts,retain=protect,
                mandatory=[v for v in cuts if v.bit_count()==1],
                restorations=[m for m in range(n) if not a[m] and any_bad[m]])


def row_frontiers(labels,facets):
    """A separate Boolean cube per facet. The all-changes union is explicit."""
    facets=tuple(facets)
    if not facets or len(facets)!=len(set(facets)) or 'any' in facets:
        raise ValueError('nonempty distinct facets required')
    groups=tuple(frozenset(g) for g in labels)
    if not all(g.issubset(facets) for g in groups):
        raise ValueError('unknown facet')
    return {'any':frontier([bool(g) for g in groups]),
            **{x:frontier([x in g for g in groups]) for x in facets}}
