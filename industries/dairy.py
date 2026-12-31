"""Milk processing. Incoming raw mass controls engineering; corrected mass prices the farm burden."""
from .services import thermal,water


def composition(d):
    fat=d.p('milk/fat','percent',[3.,3.9,5.],'生乳脂肪百分数','按生乳组成波动，非成品标示值',['milk_components'])
    protein=d.p('milk/protein','percent',[2.9,3.4,4.],'生乳蛋白百分数','按生乳组成波动，非成品标示值',['milk_components'])
    return fat,protein


def milk(d,kg,ratio=1.):
    fat,protein=composition(d)
    change=.337+.116*fat+.06*protein
    corrected=kg if d.path=='unadjusted' else kg*change
    # The farm and road are joint costs, never substitute corrected milk for the physical road tonne.
    d.raw_milk+=kg;d.inputs+=kg
    d.take('milk_farm',corrected*ratio,'milk','上游原料','生乳')
    truck=d.p('truck/refrigerated','ratio',[1.,1.18,1.45],'冷藏运输倍率','干线运输额外压缩机燃料假设')
    d.haul('milk_road',kg*ratio,'chilled',truck)
    d.r.meter('farm_basis',corrected,'kg')
    d.r.meter('farm_accounted',corrected*ratio,'kg')
    d.r.meter('fat_in',fat*kg*.01,'kg')
    d.r.meter('protein_in',protein*kg*.01,'kg')
    d.r.balance('milk_split',kg,kg*ratio+kg*(1.-ratio),'kg')


def phase_split(d,fat,ts):
    target=d.p('separator/cream','fraction',[.32,.38,.44],'稀奶油脂肪质量比','分离机浓相。涂抹脂和复配品不作直接实物认定',['separator'])
    if d.spec.get('fat_grade')=='reduced':
        lean=d.p('separator/reduced','fraction',[.006,.010,.016],'低脂标准化后乳脂','按标准化后的净分取量计。未经标签确认的低脂范围代理',['separator'])
    else:
        lean=d.p('separator/skim','fraction',[.0003,.0005,.0009],'分离后乳脂比','离心机稀相，0.05%为教学算例',['separator'])
    fat_in=fat/100.
    cream=(fat_in-lean)/(target-lean)
    d.r.guard('cream_yield',cream,.005,.99)
    serum=(ts-fat_in)/(1.-fat_in)
    return target,lean,cream,serum,fat_in


def build(d):
    from .beverage import sugar
    r=d.r;b=d.batch;k=d.route
    fat,protein=composition(d)
    non_fat=d.p('milk/remaining','fraction',[.047,.052,.054],'乳糖和矿物质等质量比','按乳糖与灰分合计的数量级',['milk_components'])
    ts=(fat+protein)*.01+non_fat
    r.guard('raw_solids',ts,.095,.16)
    r.meter('milk_solids',ts,'fraction')
    mix=0.;loss=0.;blend=0.;by=0.;ratio=1.;thermal_mass=b
    if k in ('fermented','milkdrink','frozen'):
        pct={'fermented':[0.,.058,.093],'milkdrink':[.015,.045,.088],'frozen':[.09,.145,.21]}
        mix+=sugar(d,pct[k],k)
        other=b*d.p('dairy/minor/'+k,'kg/kg',[.001,.006,.02]if k!='frozen'else [.006,.025,.08],
                '配料与发酵剂代理','稳定剂、菌种、口味料单列，复配脂肪及坚果需另查')
        d.ingredient('dairy_minor',other,'辅料','additive',leg='misc')
        mix+=other
    if k=='powder':
        out=d.p('powder/solids','fraction',[.95,.96,.98],'粉料干物比例','普通乳粉参照，不代替婴配粉配方',['dry','milkpowder'])
        limit=d.p('powder/thick','fraction',[.48,.49,.50],'浓奶干物比例','蒸发段出口',['dry'])
        feed_dm=ts;feed_fat=fat/100.
        if d.spec.get('skim'):
            target,lean,cream,serum,fat_in=phase_split(d,fat,ts)
            feed_fat=lean;feed_dm=lean+(1.-lean)*serum
            side_dm=target+(1.-target)*serum
            feed=b*out/feed_dm
            incoming=feed/(1.-cream);by=incoming-feed
            ratio=d.coproduct(feed,by,feed_dm,side_dm,'separator')
            r.meter('separator_secondary',by,'kg')
            r.balance('separator_total',incoming,feed+by,'kg')
            r.balance('separator_fat',incoming*fat_in,feed*lean+by*target,'kg')
            r.balance('separator_solids',incoming*ts,feed*feed_dm+by*side_dm,'kg')
        else:
            incoming=b*out/ts;feed=incoming
        final_fat=feed*feed_fat/b
        protein_ratio=protein*.01/(ts-fat*.01)
        if d.spec.get('fat_grade')=='skim':
            r.guard('powder_skim_fat',final_fat,0.,.015)
            r.guard('powder_dry',out,.95,1.)
            r.guard('powder_protein',protein_ratio,.34,1.)
        r.meter('powder_solids_in',feed_dm,'fraction')
        r.meter('powder_feed',feed,'kg')
        r.meter('powder_cream',by,'kg')
        r.meter('powder_final_fat',final_fat,'fraction')
        r.meter('powder_nonfat_protein',protein_ratio,'fraction')
        r.balance('powder_fat',feed*feed_fat,b*final_fat,'kg')
        thick=b*out/limit
        steam_water=feed-thick;spray_water=thick-b
        r.guard('steam_evaporation',steam_water,0.,None)
        r.guard('spray_evaporation',spray_water,0.,None)
        r.balance('evap_solids',feed*feed_dm,thick*limit,'kg')
        r.balance('powder_solids',thick*limit,b*out,'kg')
        r.balance('evap_mass',feed,thick+steam_water,'kg')
        r.balance('dryer_mass',thick,b+spray_water,'kg')
        r.meter('concentration',steam_water,'kg');r.meter('spray',spray_water,'kg')
        steam=d.p('evap/steam','kg/kg',[.08,.13,.25],'蒸发蒸汽比','蒸汽多效路线，每kg除水的蒸汽用量',['dry'])
        h=d.p('evap/steam_duty','MJ/kg',[2.,2.2,2.5],'蒸汽供热当量','未核蒸汽压力和凝水温度')
        dry=d.p('evap/dryer','MJ/kg',[3.,4.8,7.5],'喷雾段热耗','每kg喷雾除水，含空气加热及热损失，非实测')
        d.heat+=steam_water*steam*h+spray_water*dry
        d.power('dryer',spray_water*d.p('evap/fan','kWh/kg',[.08,.18,.32],'干燥辅机','雾化、送排风与粉料输送'))
        loss=steam_water+spray_water;thermal_mass=feed
    elif k in ('cream','cheese','butter')or d.spec.get('skim'):
        if k=='cheese':
            yield_=d.p('cheese/yield','fraction',[.08,.11,.16],'制酪收率','按鲜奶质量，奶酪类别、熟化和乳清回收待核',index=2-d.i)
            solid=d.p('cheese/solids','fraction',[.44,.54,.62],'干酪干物比例','半硬及再制奶酪工程压力')
            incoming=b/yield_;by=incoming-b
            rest=(incoming*ts-b*solid)/by
            r.guard('whey_dry',rest,0.,1.)
            r.balance('cheese_solids',incoming*ts,b*solid+by*rest,'kg')
            ratio=d.coproduct(b,by,solid,rest,'cheese')
        else:
            target,skim,cream,serum,fat_in=phase_split(d,fat,ts)
            rich=k in ('cream','butter')
            share=cream if rich else 1.-cream
            main=target if rich else skim;minor=skim if rich else target
            main_dm=main+(1.-main)*serum;minor_dm=minor+(1.-minor)*serum
            primary=b
            if k=='butter':
                butter=d.p('churning/fat','fraction',[.83,.84,.86],'黄油脂肪质量比','无盐黄油假设，搅乳线与终点组成需核',['churn'])
                remaining=d.p('churning/nonfat','fraction',[.012,.014,.016],'黄油非脂固形物','按原料组成与搅乳流失的工程范围',['churn'])
                outlet=d.p('churning/secondary','fraction',[.002,.005,.012],'酪乳脂肪比','随设备与温度浮动，未获得化验单',['churn'])
                r.guard('butter_water',1.-butter-remaining,0.,.16)
                primary=b*(butter-outlet)/(target-outlet)
                buttermilk=primary-b
                r.guard('churning_output',buttermilk,0.,None)
                buttermilk_dm=(primary*main_dm-b*(butter+remaining))/buttermilk
                r.guard('churning_dry',buttermilk_dm,0.,1.)
                r.balance('churning_fat',primary*target,b*butter+buttermilk*outlet,'kg')
                r.balance('churning_solids',primary*main_dm,b*(butter+remaining)+buttermilk*buttermilk_dm,'kg')
                r.balance('churning_mass',primary,b+buttermilk,'kg')
                r.meter('buttermilk',buttermilk,'kg')
                split=d.coproduct(b,buttermilk,butter+remaining,buttermilk_dm,'churn')
            incoming=primary/share;side=incoming-primary;by=incoming-b
            r.meter('separator_secondary',side,'kg')
            r.balance('separator_fat',incoming*fat_in,primary*main+side*minor,'kg')
            r.balance('separator_solids',incoming*ts,primary*main_dm+side*minor_dm,'kg')
            r.balance('separator_total',incoming,primary+side,'kg')
            ratio=d.coproduct(primary,side,main_dm,minor_dm,'separator')
            if k=='butter':ratio=ratio*split
        thermal_mass=incoming
    elif k=='milkdrink':
        incoming=b*d.p('milk/dose','fraction',[.18,.32,.64],'乳当量','含乳饮品按液态乳折算，奶粉还原未直接确认',['RX-PROTEIN'])
        blend=b-mix-incoming
    else:
        incoming=b-mix
    r.guard('physical_milk',incoming,0.,None)
    r.guard('dairy_allocation',ratio,0.,1.)
    r.meter('allocation',ratio,'fraction')
    r.balance('milk_plant',incoming+mix+blend,b+loss+by,'kg')
    milk(d,incoming,ratio)
    # Every operation after separation belongs to the focal product. Common intake service is split explicitly.
    d.power('dairy_inlet',incoming*d.p('milk/reception','kWh/kg',[.003,.009,.02],'收奶共同服务',
            '分离前冷藏、化验和泵送，联产品分配；厂内总表按原始工作量')*ratio,site=False)
    d.direct_power+=incoming*d.r.p('milk/reception','kWh/kg',d.i)
    # In this configuration the second thermal service is after any co-product split.
    if k in ('cream','cheese') or (d.spec.get('skim') and k!='powder'):thermal_mass=b
    water(d,blend,'plant',solid_loss=k in ('powder','cheese','frozen'))
    if k!='butter':
        t='ferment' if k=='fermented'else 'pasteur'if k in ('pasteurized','frozen','cream','cheese','powder')else 'uht'
        target=d.p('dairy/thermal/'+t,'degC',{'uht':[135.,140.,148.],'ferment':[90.,92.,95.],
              'pasteur':[72.,79.,90.]}[t],'主工艺热端 '+t,'以冷奶4℃为入口，均质与热回收分开',['uht','ferment'])
    if k=='butter':
        hot=d.p('churning/hot','degC',[85.,90.,95.],'搅乳前杀菌','稀奶油杀菌热端，停留和热交换待核',['churn'])
        gross=primary*.00335*(hot-4.)
        duty=gross*(1.-d.recovery('dairy'))
        d.heat+=duty*split
        d.unassigned_heat+=duty*(1.-split)
        r.balance('cream_thermal_share',duty,duty*split+duty*(1.-split),'MJ')
        r.meter('heating_before_recovery',gross,'MJ')
        gross_power=primary*d.p('churning/electric','kWh/kg',[.018,.055,.13],'产酪乳前共用电','民用制冷以外的稀奶油冷却、结晶和搅乳代理',['churn'])
        d.direct_power+=gross_power
        d.power('churn',gross_power*split,site=False)
        d.power('butter_storage',b*d.p('churning/storage','kWh/kg',[.003,.015,.05],'厂内黄油冷库','仅计算出厂前的库内用电'))
        thermal_mass=b
    else:thermal(d,target,4.,thermal_mass,.0039,name='dairy',homogenise=k!='cheese',extra_cold=d.spec['cold'])
    if k=='fermented':
        d.heat+=b*d.p('ferment/holding','MJ/kg',[.008,.035,.09],'持温阶段热损失','按发酵与罐体散热估算',['ferment'])
        d.power('ferment',b*d.p('ferment/drive','kWh/kg',[.008,.027,.065],'发酵用电','搅拌、冷却及灌装等待'))
    if k=='frozen':
        d.power('freezing',b*d.p('freezer/drive','kWh/kg',[.06,.19,.45],'凝冻与硬化电','含冻结潜热与风机，终端冷藏不在边界内'))
    d.power('dairy_process',thermal_mass*d.p('milk/line','kWh/kg',[.025,.068,.16],
          '乳品产线电力','泵送、灌装与公用设施，专用设备另列。用外部强度区间独立检查。'))

