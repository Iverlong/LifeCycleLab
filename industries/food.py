"""Registry for current adapters. New industries can supply their own builder without editing the core."""
from dataclasses import asdict
from . import dairy,beverage
from .profile import spec,WATER,JUICE,DAIRY
from .factory import Process,axes
from .packaging import packing
from core.contract import run_grid,ContractError,require,Axis


def plan(rows,mode='auto'):
    items={};specs={};gaps={}
    for k,row in sorted(rows.items()):
        try:items[k],specs[k]=spec(row,mode)
        except ContractError as e:gaps[k]=str(e)
    require(set(items)|set(gaps)==set(rows),'undisclosed rows')
    return items,specs,gaps


def run(lib,items,specs):
    bundles={};cover={}
    for pid,item in sorted(items.items()):
        profile=specs[pid]
        all_cases=[];by_scope={}
        for code,variant in [('catalog',{}),*sorted(profile['evidence_variants'].items())]:
            active=dict(profile,**variant.get('changes',{}),version=code,
                        underlying=variant.get('sources',[]))
            def build(i,point):
                d=Process(lib,i,point,active)
                (dairy if active['industry']=='dairy'else beverage).build(d)
                packing(d)
                result=d.finish()
                result['technology']=dict(route=active['route'],pack=active['pack'],
                       storage='cold'if active['cold']else 'shelf')
                return result
            settings=[*axes(active),Axis('evidence',(code,),code,'目录或有明确来源的替代技术，禁止不同来源自动拼接')]
            rows,status=run_grid(item,settings,build)
            status['local_reference']=next(v['case'] for v in rows if v['reference'])
            if code!='catalog':
                for v in rows:v['reference']=False
            all_cases.extend(rows);by_scope[code]=status
        bundles[pid]=all_cases
        cover[pid]=dict(product=pid,planned=sum(z['planned'] for z in by_scope.values()),completed=len(all_cases),
            excluded=[x for z in by_scope.values()for x in z['excluded']],subsets=by_scope)
    return bundles,cover


def outside(lib,bundles,specs):
    """Diagnostic contrasts on compatible engineering denominators. Not calibration."""
    rows={};bat=lib.sources['comparison'];zq=lib.sources['ZQ']['m3_t']
    for pid,cases in bundles.items():
        z=specs[pid];route=z['route']
        checks={}
        is_dairy=route in DAIRY
        for case in cases:
            route=z['evidence_variants'].get(case['point']['evidence'],{}).get('changes',{}).get('route',z['route'])
            x=case['meters']
            M=x['product']
            k='milk' if route=='pasteurized'else route
            def log(tag,value,ref,band,denominator,unit):
                lo,hi=band
                entry=checks.setdefault(tag,dict(source=ref,domain=[lo,hi],denominator=denominator,
                       unit=unit,values={},reference=None,outside=[],inside=[]))
                code=case['case']
                entry['values'][code]=value
                entry['inside' if lo<=value<=hi else 'outside'].append(code)
                if case['reference']:entry['reference']=code
            if is_dairy and k in bat['energy_MWh_t']:
                m=x['food_inputs']
                log('energy',(x['plant_electricity']+x['fuel']/3.6)/m,'comparison',bat['energy_MWh_t'][k],
                       '食品原料吨，未把成品质量或包装当作原料','MWh/t')
                if k in bat['sewer_m3_t']:
                    log('outflow',x['sewer']/m,'comparison',bat['sewer_m3_t'][k],'食品原料吨，排水按1 t/m³','m³/t')
            if not is_dairy and route!='waterice':
                q='mineral' if route=='mineral'else 'other_water' if route in WATER else (
                   'coffee' if route in ('coffee','latte','grainlatte')else 'protein' if route in ('plant','grain')else 'other')
                # Compare the reported general and advanced reference levels as separate upper values.
                if route not in ('pressed','carbonated','flavoured'):
                    for tag,cap in zip(('general','advanced'),zq[q]):
                        log(tag,x['water']/M,'ZQ',[0.,cap*(1.2 if q=='coffee' else 1.)],
                           '暂按合格成品吨，仅厂内生产表，辅助和办公未分给单款','m³/t')
        rows[pid]=checks
    return dict(comparisons=rows,limits=[
        'comparison为欧盟技术资料的原料吨口径。主产品不低于八成才有参考意义。计入厂内终端燃料和用电，未含来料运输和外购材料生产。与不同统计规则和厂务范围的差距须用现场表确认。',
        'ZQ仅为跨期跨地区的生产用水压力。不把企业取水与净水厂供水、生产线用水强行等同。计量范围较窄时，低于对照亦不能构成达标证明。未能绑定的分类不作对照。',
        '未针对参照调参。区间内表示尚未排除，区间外保留异议。没有可比外部基准的行保留空集合。'])

