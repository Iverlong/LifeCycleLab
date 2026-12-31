"""Exact pairwise bounds for finite foreground menus and a common factor box.

Only numerical columns, identities, masks and optional exposure counts are
used here. A backend can bind these to any two axes in any industry.
"""
from collections import defaultdict,Counter
import math,gzip,hashlib,json,sys
from pathlib import Path
import numpy as np
from scipy.spatial.distance import cdist

EPS=1.e-12

def need(k,msg):
    if not k:raise ValueError(str(msg))
def packed(x):
    return json.dumps(x,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()
def sha(b):return hashlib.sha256(b).hexdigest()
def identical(x,y):return math.isclose(x,y,rel_tol=1.e-10,abs_tol=1.e-10)
def state(lo,hi):
    if lo>EPS:return 'left_higher'
    if hi< -EPS:return 'right_higher'
    if lo< -EPS and hi>EPS:return 'reversible'
    if lo>=-EPS and hi<=EPS:return 'equal'
    return 'touches'

class Menu:
    """One row normalised to an agreed basis, including its original points."""
    def __init__(self,candidates,lower,upper,link):
        self.rows=candidates;self.link=link
        v=np.array([r['loads']for r in candidates],float)
        self.count=np.array([r['count']for r in candidates],float)
        self.mask=np.array([r['mask']for r in candidates],np.int32)
        self.point=np.array([r['point']for r in candidates],np.int32)
        self.label=np.array([r['label']for r in candidates],np.int32)
        self.ref=np.array([r['ref']for r in candidates],bool)
        a,b=np.array(lower),np.array(upper)
        need(v.ndim==2 and v.shape[1]==len(a)==len(b)>0 and np.isfinite(v).all()
            and np.isfinite(a).all()and np.isfinite(b).all()and (a<=b).all(),'factor basis')
        need((np.isfinite(self.count)&(self.count>=0)).all() and (self.mask>=0).all()and
             (self.mask<=3).all()and (self.ref&(self.mask==0)).sum()==1,'invalid options')
        self.mid=v@((a+b)*.5);self.half=v*((b-a)*.5)
        self.domain=sha(packed([a.tolist(),b.tolist()]))
    def witness(self,i):
        return self.rows[int(i)]['id']

def scan(a,b):
    """Within one pair an upstream coefficient has a single common value."""
    need(a.domain==b.domain,'inconsistent factor ranges')
    center=a.mid[:,None]-b.mid[None,:]
    deviation=cdist(a.half,b.half,metric='cityblock')
    l=(center-deviation).ravel();h=(center+deviation).ravel()
    n=(a.count[:,None]-b.count[None,:]).ravel()
    need(np.isfinite(l).all()and np.isfinite(h).all(),'overflow')
    masks=a.mask[:,None]|b.mask[None,:]
    domains=dict(origin=masks==0,axis1=(masks&2)==0,axis2=(masks&1)==0,
                 left=np.broadcast_to(b.mask[None,:]==0,masks.shape),
                 right=np.broadcast_to(a.mask[:,None]==0,masks.shape),
                 both=np.ones(masks.shape,bool))
    if a.link is not None and a.link==b.link:domains['linked']=a.label[:,None]==b.label[None,:]
    technical=dict(reference=a.ref[:,None]&b.ref[None,:],
                synchronized=a.point[:,None]==b.point[None,:],independent=np.ones(masks.shape,bool))
    def witness(index):
        i,j=divmod(int(index),masks.shape[1])
        return [a.witness(i),b.witness(j)]
    def bound(ix):
        if not len(ix):return None
        il=ix[l[ix].argmin()];iu=ix[h[ix].argmax()]
        lo=float(l[il]);hi=float(h[iu]);verdict=state(lo,hi)
        result=dict(n=len(ix),min=lo,max=hi,low=witness(il),high=witness(iu),status=verdict)
        if verdict in ('left_higher','right_higher'):
            sign=1 if verdict=='left_higher'else -1
            result['aggregate']=lo if sign==1 else -hi
            relevant=ix[(sign*n[ix])< -EPS]
            if len(relevant):
                values=(l[relevant] if sign==1 else -h[relevant])/(-sign*n[relevant])
                pos=values.argmin();k=relevant[pos]
                result['per_count']=dict(level=float(values[pos]),count_delta=float(n[k]),pair=witness(k))
            else:result['per_count']=None
        return result
    answer={}
    for stage,t in technical.items():
        answer[stage]={key:bound(np.flatnonzero(t&mask)) for key,mask in domains.items()}
    return answer

def generate(runfile,source,out):
    need(runfile.resolve()not in out.resolve().parents,'do not write in run')
    a=(runfile/'seal.json').read_bytes();frozen=json.loads(a)
    raw=source.read_bytes();blob=json.loads(gzip.decompress(raw))
    need(blob['seal']==sha(a) and blob['lock']==frozen['software']['lock'],'unmatched experiment')
    def doc(k):
        path='docs/'+k+'.json';data=(runfile/'delivery'/path).read_bytes()
        need(sha(data)==frozen['delivery'][path],path)
        return json.loads(data)
    factors=doc('factors');inv=doc('inventory');pairs=doc('counterexamples')['pairs']
    need(set(inv)==set(blob['variants']),'incomplete case set')
    keys=sorted(factors)
    lower,nominal,upper=zip(*(factors[k]['values']for k in keys))
    points={};identities={};candidates=defaultdict(list);units={};facts=blob['features']
    for case,options in sorted(blob['variants'].items()):
        record=inv[case];pid=record['product'];basis=record['equivalent']
        need(basis>0 and units.setdefault(pid,record['equivalent_unit'])==record['equivalent_unit'],'unit')
        point=points.setdefault(packed(record['point']),len(points))
        need(sum(r['mask']==0 for r in options)==1,'missing control')
        for j,r in enumerate(options):
            # Optional linkage compares full foreground choice identity.
            symbol=(r['pack'],r['size'])
            label=identities.setdefault(symbol,len(identities))
            need(not(r['coef'].keys()-factors.keys()),'unmatched factor')
            qty=[r['coef'].get(k,0.)/basis for k in keys]
            need(identical(sum(x*y for x,y in zip(qty,nominal)),r['central']),'intensity')
            candidates[pid].append(dict(id=[case,j],loads=qty,count=r['count']/basis,mask=r['mask'],
                 point=point,label=label,ref=record['reference']))
    menus={k:Menu(v,lower,upper,facts[k]['size_source'])for k,v in candidates.items()}
    results={};tally=Counter()
    for index,(key,record)in enumerate(sorted(pairs.items()),1):
        x=record['left'];y=record['right'];need(units[x]==units[y]==record['unit'],'incomparable')
        z=scan(menus[x],menus[y])
        for k,tag,n in [('reference','common_factors',1),('synchronized','same_switches',record['same_points']),
                        ('independent','independent',record['cartesian_points'])]:
            old=record[tag];new=z[k]['origin']
            if not n:
                need(old is None and not any(z[k].values()),'unmatched scenarios');continue
            need(n==new['n'] and identical(new['min'],old['min']['value'])and identical(new['max'],old['max']['value'])
                 and (new['status']=='reversible')==old['reversible'],'lost prior pair')
            for layer,obj in z[k].items():
                if not obj:continue
                need(obj['min']<=new['min']+1.e-10 and obj['max']>=new['max']-1.e-10,'not nested')
            tally[k]+=1;tally[k+'_cells']+=z[k]['both']['n']
        results[key]=z
        if index%600==0:print(index,dict(tally),flush=True)
    print(len(results),dict(tally),flush=True)
    data=gzip.compress(packed(dict(schema='choice-frontier/1',seal=sha(a),options=sha(raw),
         implementation=sha(Path(__file__).read_bytes()),pairs=results,counts=tally)),compresslevel=5,mtime=0)
    if out.exists():need(sha(data)==sha(out.read_bytes()),'prior result differs')
    else:
        with out.open('xb')as f:f.write(data)
    print(out,len(data),sha(data))
if __name__=='__main__':
    if len(sys.argv)!=3:raise SystemExit('choice_frontier.py run output.json.gz')
    out=Path(sys.argv[2])
    generate(Path(__file__).resolve().parents[1]/'runs'/sys.argv[1],out.with_name('options.json.gz'),out)
