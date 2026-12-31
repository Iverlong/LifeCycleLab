"""Joint propagation of independent or correlated positive multipliers.

An optional read-only analysis layer. It consumes a sealed activity graph and
a separate plan containing signed-off numeric assumptions, with no need to
rerun any provider. No guesses are made about unmeasured variance.

Only multilinear uncertain paths are accepted. All balance identities are
checked coefficient by coefficient, and finite-box extrema are exact at
corners. Reject unsupported graphs instead of silently linearizing them.
"""
from __future__ import annotations
import argparse,hashlib,itertools,json,math
from collections import Counter,defaultdict
from pathlib import Path
import numpy as np
from scipy.special import ndtri
from scipy.stats import qmc

def require(condition,message):
    if not condition:raise ValueError(message)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def load(path):
    def separate(pairs):
        d=dict(pairs)
        require(len(d)==len(pairs),'duplicate key in JSON')
        return d
    return json.loads(Path(path).read_bytes(),object_pairs_hook=separate)
def near(a,b,where,tol=2.e-10):
    require(math.isfinite(a)and math.isfinite(b)and abs(a-b)<=tol*max(1.,abs(a),abs(b)), f'{where}: {a} != {b}')
def scalar(n):
    require(type(n)in (int,float)and math.isfinite(n),'invalid numeric value')
    return float(n)

# A monomial is indexed by a bit per independent *input*. The actual
# multipliers need not be mutually independent.
def tidy(p):
    return {k:v for k,v in p.items() if v!=0.}or {0:0.}
def plus(a,b,sign=1.):
    return tidy({k:a.get(k,0.)+sign*b.get(k,0.)for k in a.keys()|b.keys()})
def scale(a,f):return tidy({k:v*f for k,v in a.items()})
def times(a,b):
    if a.keys()=={0}:return scale(b,a[0])
    if b.keys()=={0}:return scale(a,b[0])
    out=defaultdict(float)
    for i,u in a.items():
        for j,v in b.items():
            require(not(i&j),'repeated uncertain power, outside the multilinear domain')
            out[i|j]+=u*v
    return tidy(out)
def constant(p):
    require(p.keys()=={0},'random denominator or exponent')
    return p[0]
def power(a,b):
    y=constant(b)
    if y==1:return a
    if y==0:return {0:1.}
    return {0:math.pow(constant(a),y)}
def ratio(a,b):return scale(a,1./constant(b))
def piece(a,b,minimum=True):
    diff=plus(a,b,-1.)
    if min(diff.values())>=0:return b if minimum else a
    if max(diff.values())<=0:return a if minimum else b
    raise ValueError('switching minimum or maximum requires a piecewise model')
OPS={'min':piece,'max':lambda a,b:piece(a,b,False),'+':plus,'-':lambda a,b:plus(a,b,-1.),'*':times,'/':ratio,'^':power}
def evaluate(nodes,args):
    values=[]
    for t in nodes:
        if t[0]=='num':p={0:scalar(t[1])}
        elif t[0]=='read':
            require(type(t[1])is int and 0<=t[1]<len(args),'invalid input slot')
            p=args[t[1]]
        else:
            op,i,j=t
            require(op in OPS and type(i)is int and type(j)is int and 0<=min(i,j)<=max(i,j)<len(values),'unsupported operation or reference')
            p=OPS[op](values[i],values[j])
        values.append(p)
    return values
def at_one(p):return math.fsum(p.values())
def evaluate_point(p,m):
    return math.fsum(v*math.prod(m[i]for i in range(k.bit_length()) if k&(1<<i))for k,v in p.items())
def freeze(p):return tuple(sorted(p.items()))

class Law:
    """Use a common multiplier for the same input, in every process and product."""
    def __init__(self,plan):
        self.names=[];self.bits={};variances=[]
        require(plan['schema']=='joint-multipliers/1','unknown plan')
        require(plan['scope']in ('component_only','total_declared'),'state variance scope')
        require(bool(plan['basis'].strip()),'missing assumption statement')
        for j,s in enumerate(plan['variables']):
            key=(s['table'],s['key'])
            require(key[0]in ('parameters','factors')and isinstance(key[1],str)and key[1]and key not in self.bits,'duplicate or invalid input')
            require(s['source'].strip()and s['unit'].strip(),'supply unit and source')
            v=scalar(s['log_variance'])
            require(0<=v<=20,'unsupported log variance')
            self.names.append('/'.join(key));self.bits[key]=1<<j
            variances.append(v)
        d=len(variances)
        require(1<=d<=12,'exact corner analysis supports 1 to 12 inputs per plan')
        std=np.sqrt(variances)
        corr=np.array(plan.get('correlation',np.eye(d)),dtype=float)
        require(corr.shape==(d,d)and np.all(np.isfinite(corr)) and np.max(abs(corr-corr.T))<1.e-12
                and np.allclose(corr.diagonal(),1.,rtol=0,atol=1.e-12),'bad correlation matrix')
        require(np.linalg.eigvalsh(corr).min()>=-1.e-12,'correlation matrix is not positive semidefinite')
        self.cov=std[:,None]*corr*std
        values,vectors=np.linalg.eigh(self.cov)
        self.factor=np.diag(std)if np.array_equal(corr,np.eye(d))else vectors@np.diag(np.sqrt(np.maximum(0.,values)))
        self.d=d;self.reps=plan['scrambles'];self.power=plan['power'];seed=plan['seed']
        require(type(seed)is int and 0<=seed<2**32 and type(self.reps)is int and type(self.power)is int
            and 1<=self.reps<=32 and 5<=self.power<=17 and self.reps*2**self.power<=524288,'sample limits')
        blocks=[]
        for offset in range(self.reps):
            sampler=qmc.Sobol(d=d,scramble=True,seed=(seed+offset)%2**32)
            points=sampler.random_base2(self.power)
            require(np.all((points>0.)&(points<1.)),'sample hits unbounded endpoint, use another seed')
            blocks.append(np.exp(ndtri(points)@self.factor.T))
        self.points=np.vstack(blocks)
        self.n=len(self.points);self.cache={0:np.ones(self.n)}
        self.mom={};self.cross={}
        self.hash=hashlib.sha256(self.points.astype('<f8').tobytes()).hexdigest()
    def moment(self,k):
        if k not in self.mom:
            s=[i for i in range(k.bit_length())if k&(1<<i)]
            self.mom[k]=math.exp(.5*math.fsum(self.cov[i,j]for i in s for j in s))
        return self.mom[k]
    def cov_term(self,k,l):
        if not k or not l:return 0.
        if k>l:k,l=l,k
        if (k,l)not in self.cross:
            inner=math.fsum(self.cov[i,j] for i in range(k.bit_length()) if k&(1<<i)
                for j in range(l.bit_length())if l&(1<<j))
            self.cross[k,l]=self.moment(k)*self.moment(l)*math.expm1(inner)
        return self.cross[k,l]
    def covariance(self,p,q):
        return math.fsum(x*y*self.cov_term(i,j) for i,x in p.items()for j,y in q.items()if i and j)
    def stats(self,p):
        var=self.covariance(p,p)
        require(var>=-1.e-13,'negative analytic variance')
        return math.fsum(v*self.moment(k) for k,v in p.items()),math.sqrt(max(0.,var))
    def draws(self,p):
        result=np.zeros(self.n)
        for k,v in p.items():
            if k not in self.cache:
                self.cache[k]=np.prod(self.points[:,[i for i in range(k.bit_length())if k&(1<<i)]],axis=1)
            result+=v*self.cache[k]
        return result

def combine(a,b):
    window=dict(a)
    for i,(x,y)in b.items():
        l,r=window.get(i,(x,y))
        window[i]=(max(x,l),min(y,r))
        require(window[i][0]<=1.<=window[i][1],'no common registered interval')
    return window

def corners(box,d):
    keys=sorted(box)
    for combo in itertools.product(*(sorted(set(box[i]))for i in keys)):
        values=[1.]*d
        for i,c in zip(keys,combo):values[i]=c
        yield values

def check_point(p,x):
    return evaluate_point(p,x)

def extrema(p,box,law):
    require(all((k>>i)&1==0 or i in box for k in p for i in range(k.bit_length())),'unbounded uncertain coordinate')
    options=[(check_point(p,x),x)for x in corners(box,law.d)]
    lo,x=min(options);hi,y=max(options)
    return dict(low=lo,high=hi,at_low=x,at_high=y,vertices=len(options))

def displacement(p,box,law):
    """Smallest relative movement from 1 to the declared low or high on each
    axis. Nested boxes and a multi-affine objective permit global bisection.
    Also enumerate ALL inclusion-minimal reversing coordinate sets.
    """
    direction=1. if at_one(p)>0 else -1.
    preconditions=tuple(sorted(i for i,(a,b)in box.items()if a!=b))
    def opposite(q):return q['low'] if direction==1 else -q['high']
    def restricted(radius,subset):
        return {i:(1.+radius*(a-1.),1.+radius*(b-1.))if i in subset else (1.,1.)
            for i,(a,b)in box.items()}
    lo=0.;hi=1.
    require(opposite(extrema(p,box,law))<0.,'no sign change')
    for _ in range(40):
        mid=(lo+hi)/2.
        if opposite(extrema(p,restricted(mid,preconditions),law))<=0.:hi=mid
        else:lo=mid
    close=extrema(p,restricted(hi,preconditions),law)
    point=close['at_low'] if direction==1 else close['at_high']
    sufficient=[]
    for n in range(1,len(preconditions)+1):
        for xs in itertools.combinations(preconditions,n):
            if any(set(e['index'])<=set(xs)for e in sufficient):continue
            q=extrema(p,restricted(1.,xs),law)
            if opposite(q)<-1.e-10:
                witness=q['at_low'] if direction==1 else q['at_high']
                sufficient.append(dict(index=list(xs),multiplier=witness,value=evaluate_point(p,witness)))
    require(sufficient,'missing minimal set')
    return dict(fraction_low=lo,fraction_high=hi,first_tie=point,minimal_sets=sufficient)

class Study:
    def __init__(self,folder,plan):
        self.folder=Path(folder)
        need_hash=sha(self.folder/'seal.json')
        require(need_hash==plan['seal'],'plan belongs to another release')
        self.seal=load(self.folder/'seal.json')
        self.plan=plan;self.law=Law(plan)
        self.params=self.open('parameters');self.factors=self.open('factors')
        self.inventory=self.open('inventory');self.rules=self.open('rules')
        self.act=self.open('activities');self.pairs=self.open('counterexamples')['pairs']
        self.cards=self.open('cards')
        for x in plan['variables']:
            meta=(self.params if x['table']=='parameters'else self.factors)[x['key']]
            require(meta['unit']==x['unit'],'different unit for '+x['key'])
            require(not(x['table']=='parameters'and x['key'].startswith('basis/')),'functional amount is fixed')
            a,b,c=map(scalar,meta['values'])
            require(0<a<=b<=c,'lognormal multiplier requires a strictly positive input')
        self.counts=Counter()
        self.cases_by_bit=defaultdict(set);self.products_by_bit=defaultdict(set)
        self.invalid_cache={}
        self.summary_cache={}
        self.draw_masks={}
    def open(self,name):
        rel='docs/'+name+'.json';f=self.folder/'delivery'/rel
        require(sha(f)==self.seal['delivery'][rel],'unbound archive '+name)
        return load(f)
    def compile(self,key,item):
        rule,bindings=self.rules['bindings'][item['program']]
        program=self.rules['patterns'][rule]
        original=self.act[item['result']]
        box={};guards=[]
        def value(table,name,j):
            v=(self.params if table=='parameters'else self.factors)[name]['values']
            require(type(j)is int and 0<=j<len(v),'input level')
            mid=scalar(v[j])
            bit=self.law.bits.get((table,name),0)
            if bit:
                i=bit.bit_length()-1
                box.update(combine(box,{i:(v[0]/mid,v[-1]/mid)}))
                self.cases_by_bit[i].add(key);self.products_by_bit[i].add(item['product'])
            return {bit:mid}
        def limit(poly,low,high):
            point=at_one(poly)
            require((low is None or point>=low-2.e-10)and(high is None or point<=high+2.e-10),'invalid registered value '+key)
            if poly.keys()!={0}:guards.append((freeze(poly),low,high))
        args=[value('parameters',name,level) for name,level in bindings]
        values=evaluate(program['nodes'],args)
        def get(i):
            require(type(i)is int and 0<=i<len(values),'bad output position')
            return values[i]
        for which,bal in program['balances'].items():
            a=get(bal['inlet']);b=get(bal['outlet'])
            for k in a.keys()|b.keys():near(a.get(k,0.),b.get(k,0.),'conservation '+which)
            self.counts['balances']+=1
        for name,t in program['meters'].items():
            m=get(t['node']);near(at_one(m),original['meters'][name],'meter '+name)
            if not t['signed']:limit(m,0.,None)
            self.counts['meters']+=1
        for name,t in program['limits'].items():
            limit(get(t['node']),t['low'],t['high'])
            self.counts['limits']+=1
        total={0:0.}
        require(set(original['quantities'])<=set(program['flows']),'unmapped foreground flow')
        for name,t in program['flows'].items():
            q=get(t['quantity'])
            if name not in original['quantities']:
                near(at_one(q),0.,'missing activity '+name,1.e-13)
                self.counts['verified_sparse_zero']+=1
            else:near(at_one(q),original['quantities'][name],'activity '+name)
            limit(q,0.,None)
            bg=value('factors',t['source'],1)
            total=plus(total,times(q,bg));self.counts['flows']+=1
        near(at_one(total),item['impact'],'model '+key)
        require(item['equivalent']>0,'invalid functional amount')
        norm=scale(total,1./item['equivalent'])
        near(at_one(norm),item['intensity'],'intensity '+key)
        return norm,box,tuple(sorted(set(guards),key=str))
    def mask(self,box):
        k=tuple(sorted(box.items()))
        if k not in self.draw_masks:
            good=np.ones(self.law.n,dtype=bool)
            for i,(lo,hi) in box.items():
                v=self.law.points[:,i]
                good&=(v>=lo)&(v<=hi)
            self.draw_masks[k]=good
        return self.draw_masks[k]
    def admissible(self,guards,box):
        # Box pass requires every corner to satisfy every guard. This is a
        # proof for the full box because each guard is also multilinear.
        ok=True;valid=np.ones(self.law.n,dtype=bool)
        for g in guards:
            k,lo,hi=g
            if g not in self.invalid_cache:
                y=self.law.draws(dict(k))
                passed=np.isfinite(y)
                if lo is not None:passed&=y>=lo-2.e-10
                if hi is not None:passed&=y<=hi+2.e-10
                self.invalid_cache[g]=None if np.all(passed)else passed
            mask=self.invalid_cache[g]
            if mask is not None:valid&=mask
            # Most variable quantities are nonnegative with all coefficients
            # positive. Avoid redundant enumeration in that special case.
            if hi is None and lo is not None and lo<=0. and min(v for i,v in k)>=0.:continue
            z=extrema(dict(k),box,self.law)
            ok&=(lo is None or z['low']>=lo-2.e-10)and(hi is None or z['high']<=hi+2.e-10)
        return valid,bool(ok)
    def summary(self,p,box,guards):
        key=(freeze(p),tuple(sorted(box.items())),guards)
        if key in self.summary_cache:return self.summary_cache[key]
        law=self.law
        b=at_one(p);mean,sd=law.stats(p)
        bounds=extrema(p,box,law)
        sims=law.draws(p)
        valid,cert=self.admissible(guards,box)
        inside=valid&self.mask(box)
        require(np.all(np.isfinite(sims)),'invalid finite simulation')
        def quantiles(arr):
            return np.quantile(arr,[.05,.5,.95]).tolist() if len(arr)else None
        tol=1.e-10
        def events(x):
            return [int(np.sum(x < -tol)),int(np.sum(np.abs(x)<=tol)),int(np.sum(x>tol))]
        out=dict(nominal=b,coefficients=p,box=box,bounds=bounds,box_certified=cert,
            mean_math=mean,sd_math=sd,mean_sample=float(sims.mean()),sd_sample=float(sims.std()),
            valid=int(np.sum(valid)),inside=int(np.sum(inside)),
            q_valid=quantiles(sims[valid]),q_inside=quantiles(sims[inside]),
            signs_valid=events(sims[valid]),signs_inside=events(sims[inside]))
        reps=sims.reshape(law.reps,-1)
        splits=valid.reshape(law.reps,-1)
        out['signs_by_repeat']=[events(x[z])for x,z in zip(reps,splits)]
        self.summary_cache[key]=out
        return out
    def run(self):
        by_product={};details={};pairs={};uses=Counter()
        def one(v):return 1 if v>1.e-10 else -1 if v< -1.e-10 else 0
        for key,item in sorted(self.inventory.items()):
            p,box,guards=self.compile(key,item)
            for k in set(i for mask in p for i in range(mask.bit_length())if mask&(1<<i)):uses[k]+=1
            if item['reference']:
                name=item['product']
                require(name not in by_product and self.cards[name]['reference']==key,'baseline not unique')
                by_product[name]=(key,p,box,guards)
            summary=self.summary(p,box,guards)
            details[key]=dict(product=item['product'],unit=item['equivalent_unit'],reference=item['reference'],**summary)
        require({n for n,r in self.cards.items()if r.get('reference')}==set(by_product),'incomplete baseline list')
        for key,pair in sorted(self.pairs.items()):
            left,right=pair['left'],pair['right']
            a,x,bx,gx=by_product[left];b,y,by,gy=by_product[right]
            require(details[a]['unit']==details[b]['unit']==pair['unit'],'incomparable units')
            p=plus(x,y,-1.)
            info=self.summary(p,combine(bx,by),tuple(sorted(set(gx)|set(gy),key=str)))
            near(info['nominal'],pair['central'],'pair '+key)
            cov=self.law.covariance(x,y)
            apart=details[a]['sd_math']**2+details[b]['sd_math']**2
            near(apart-2.*cov,info['sd_math']**2,'paired variance')
            bounds=info['bounds'];direction=one(info['nominal'])
            crossing=one(bounds['low'])<0<one(bounds['high'])
            identical=max(abs(v)for v in p.values())<1.e-12
            if crossing and info['box_certified']:decision='reverse'if direction else 'tie_splits'
            elif identical:decision='identical'
            elif not info['box_certified']:decision='unproven'
            elif one(bounds['low'])==one(bounds['high'])!=0:decision='fixed_sign'
            else:decision='touches_tie'
            threshold=displacement(p,combine(bx,by),self.law) if decision=='reverse' else None
            pairs[key]=dict(left=left,right=right,unit=pair['unit'],decision=decision,threshold=threshold,
                covariance=cov,sd_if_separate=math.sqrt(apart),**info)
        targets={}
        for i,name in enumerate(self.law.names):
            require(self.cases_by_bit[i],'input has no dependent program: '+name)
            targets[name]=dict(bound=len(self.cases_by_bit[i]),products=len(self.products_by_bit[i]),
                with_climate_dependency=uses[i])
        return dict(schema='joint-outcome/1',plan=self.plan,source=self.seal['software']['signatures']['entire'],
            implementation=sha(Path(__file__)),draws=self.law.n,sample_hash=self.law.hash,
            inputs=targets,checks=dict(self.counts),counts=dict(total=len(self.cards),modeled=len(by_product),
                unresolved=len(self.cards)-len(by_product),cases=len(details),pairs=len(pairs),
                decisions=dict(Counter(p['decision']for p in pairs.values()))),
            cases=details,pairs=pairs)

def export(run,plan,dest):
    out=Study(run,plan).run()
    data=json.dumps(out,ensure_ascii=False,allow_nan=False,separators=(',',':'),sort_keys=True).encode('utf8')
    dest=Path(dest)
    if dest.exists():require(dest.read_bytes()==data,'output changed, choose a fresh destination')
    else:
        dest.parent.mkdir(parents=True,exist_ok=True)
        with dest.open('xb')as f:f.write(data)
    return out

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('run',type=Path)
    p.add_argument('plan',type=Path)
    p.add_argument('out',type=Path)
    args=p.parse_args()
    print(export(args.run,load(args.plan),args.out)['counts'])
