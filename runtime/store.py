"""Local content binding, resumable checkpoints and read-only releases."""
from pathlib import Path
import os,re,sys,platform,json,datetime,subprocess,shutil
from hashlib import sha256
import numpy,scipy,yaml
from core.contract import require,canonical,digest
from . import tidas
from .workspace import fetch,sha,FILES

ROOT=Path(__file__).resolve().parents[1]
NATIVE=('prepared.json','result.json','calc_lcia.json','values.json')


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace('+00:00','Z')


def path(kind,code):
    require(kind in ('runs','releases','attempts'),'unknown root')
    require(re.fullmatch('[a-z][a-z0-9_-]{0,40}',code)and not Path(code).is_reserved(),'unsafe label')
    out=ROOT/kind/code
    require(out.resolve()==out,'redirected path')
    return out


def write_bytes(p,data):
    p=Path(p)
    require(p.resolve().is_relative_to(ROOT) and p.absolute()==p.resolve(),'redirected write')
    p.parent.mkdir(exist_ok=True,parents=True)
    q=p.with_name(p.name+'.'+str(os.getpid())+'.tmp')
    with q.open('xb')as f:
        f.write(data);f.flush()
    os.replace(q,p)


def save(p,obj):write_bytes(p,canonical(obj)+b'\n')
def load(p):return json.loads(p.read_bytes())
def h(p):return sha(p.read_bytes())


def tree(p):
    out={}
    for f in sorted(p.rglob('*')):
        require(f.resolve()==f,'link in archive')
        if f.is_file():out[f.relative_to(p).as_posix()]=h(f)
    return out


def code():
    sources=[ROOT/'lab.py']
    for name in ('core','industries','runtime','datasets'):
        sources.extend(file for file in (ROOT/name).rglob('*') if file.is_file()and file.suffix in ('.py','.mjs','.json'))
    return {k.relative_to(ROOT).as_posix():h(k)for k in sorted(sources)}


def runtime_id():
    node,script,adapters=tidas._runtime()
    adapters=Path(adapters)
    meta=load(adapters.parents[2]/'package.json')
    return dict(python=platform.python_version(),numpy=numpy.__version__,scipy=scipy.__version__,
        yaml=yaml.__version__,node=subprocess.check_output([node,'--version'],encoding='utf8').strip(),
        cli=meta.get('version'),calculation=h(adapters/'model-calculation.js'),extraction=h(adapters/'calculation.js'),
        method=tidas.METHOD_ID,method_version=tidas.METHOD_VERSION,platform=platform.system())


def fingerprint(table):
    parts={k:digest({n:v for n,v in table.items()if n.startswith(k+'/')})
         for k in ['core','industries','datasets','runtime']}
    return dict(parts=parts,entire=digest(table))


def freeze(label,reason):
    dest=path('releases',label)
    require(reason.strip()and not dest.exists(),'use a new immutable release name')
    table=code();rt=runtime_id()
    for k in table:write_bytes(dest/'source'/k,(ROOT/k).read_bytes())
    require(tree(dest/'source')==table==code(),'source snapshot mismatch')
    descriptor=dict(at=now(),reason=reason,label=label,files=table,signatures=fingerprint(table),runtime=rt)
    save(dest/'lock.json',descriptor)
    return descriptor


def locked(label,active=True):
    base=path('releases',label);p=base/'lock.json'
    q=load(p)
    require(q['label']==label and tree(base/'source')==q['files']and fingerprint(q['files'])==q['signatures'],'release changed')
    if active:
        require(code()==q['files'],'active software differs from release')
        require(runtime_id()==q['runtime'],'runtime differs from release')
    return dict(label=label,lock=h(p),signatures=q['signatures'],runtime=q['runtime'],at=q['at'])


def verify(label):
    base=path('runs',label)
    f=load(base/'seal.json');settings=load(base/'session.json')
    require(f['label']==label and f['session']==h(base/'session.json'),'wrong scope')
    require(f['software']==locked(settings['software']['label'],active=False)==settings['software'],'software mismatch')
    for name in ('inputs','delivery','results'):
        require(tree(base/name)==f[name],name+' changed')
    require(h(base/'journal.json')==f['journal'] and h(base/'checkpoint.json')==f['checkpoint'],'record changed')
    return f


def capture(label,workspace,adapter,release,annex=None):
    software=locked(release)
    base=path('runs',label)
    require(not (base/'seal.json').exists(),'sealed run is read-only')
    data=fetch(workspace)
    if annex:
        file=Path(annex).resolve(strict=True)
        require(file.is_file() and file.suffix.lower()=='.json','explicit evidence JSON only')
        data['supplement.json']=file.read_bytes()
    values={f:sha(b)for f,b in data.items()}
    settings=dict(label=label,adapter=adapter,software=software,inputs=values)
    session=base/'session.json'
    if session.exists():
        require(load(session)==settings and tree(base/'inputs')==values,'cannot resume after inputs changed')
    else:
        require(not base.exists(),'incomplete run name already exists')
        for k,b in data.items():write_bytes(base/'inputs'/k,b)
        require(tree(base/'inputs')==values,'input capture mismatch')
        save(session,settings)
    return base,settings


class Journal:
    def __init__(self,root):
        self.file=root/'journal.json'
        self.rows=load(self.file) if self.file.exists()else []
        self.version=root.name
    def add(self,key,text,*,call=None,observed=None,targets=None,action='compute',tool='python'):
        if any(r['stage']==key for r in self.rows):return
        entry=dict(version=self.version,session='production',kind='note',actor='assistant',stage=key,at=now(),text=text)
        if call:
            require(observed is not None,'missing result')
            body=canonical(observed).decode('utf8')
            evidence=dict(action=action,call=call,status='completed',output=body,targets=targets or [])
            entry.update(tool=tool,call=call,kind='tool_result',evidence=evidence)
        self.rows.append(entry);save(self.file,self.rows)
        print(entry['at'],key,text[:91],flush=True)
    def publish(self,file):
        write_bytes(file,b''.join(canonical(x)+b'\n'for x in self.rows))

