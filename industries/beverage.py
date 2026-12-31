"""Mass-conserving beverage technologies, independent of any brand or product ID."""
from .profile import WATER,JUICE
from .services import water,thermal


def fruit(d,amount):
    b=d.batch;r=d.r
    yield_=d.p('fruit/yield','kg/kg',[.37,.5,.67],'单倍汁产率','以原果湿质量折取单倍汁，果种和压榨方式待核',['RX-ORANGE'],index=2-d.i)
    crop=amount/yield_;pulp=crop-amount
    gross=d.p('fruit/feed_solids','fraction',[.09,.117,.16],'汁干物比例','橙汁近似混合汁',['ORJ'])
    copro=d.p('fruit/rest_solids','fraction',[.111,.175,.249],'渣干物比例','鲜渣质量分配试验',['PULP'])
    allocated=d.coproduct(amount,pulp,gross,copro,'fruit')
    r.guard('juice_share',allocated,0.,1.)
    concentrate=d.route!='pressed'
    vapour=amount*d.p('juice/concentrate','fraction',[.50,.70,.80],'浓缩移除比例','移除水质量除以单倍汁湿质量，补水计在厂内',['RX-ORANGE']) if concentrate else 0.
    received=amount-vapour
    r.guard('juice_dry_minimum',received-amount*gross,0.,None)
    r.balance('juice_liquid',amount*(1.-gross),vapour+(received-amount*gross),'kg')
    r.meter('juice_received',received,'kg')
    r.balance('juice_plant',crop,received+pulp+vapour,'kg')
    r.meter('gross_crop',crop,'kg');r.meter('fruit_residue',pulp,'kg');r.meter('concentrate_evap',vapour,'kg')
    r.meter('allocation',allocated,'fraction')
    d.ingredient('fruit',crop,'果蔬',leg='fresh',ratio=allocated)
    if d.path=='full':
        d.take('wet_organic',pulp,'waste','上游原料','有机残渣')
        d.haul('fruit_residue',pulp,'return')
    d.haul('intermediate_road',received,'chilled' if not concentrate else 'ingredient')
    pre=d.p('fruit/press','kWh/kg',[.004,.012,.035],'压榨用电','每kg入厂湿原料，破碎及压榨')
    d.power('press',crop*pre*allocated,'上游原料',site=False)
    wash=crop*d.p('fruit/water','kg/kg',[.1,.25,.55],'供应商果蔬清洁','单独水表，假设市政供水')
    waste=wash*(1.-d.p('washing/evap','fraction',[.02,.06,.12],'洗水蒸发及带离','未计入排水比例，冷却塔与绿化用水需另查'))
    d.external_water+=wash;d.external_sewer+=waste
    d.take('fruit_water',wash*allocated,'water','上游原料','给排水')
    d.take('fruit_waste',waste*allocated,'effluent','上游原料','给排水')
    if concentrate:
        d.power('concentrating',vapour*d.p('fruit/evap_e','kWh/kg',[.008,.018,.04],
                     '浓缩辅机电','按除水量计'),'上游原料',site=False)
        d.gas('supply_heat',vapour*d.p('fruit/evap_h','MJ/kg',[.28,.63,1.55],
                     '多效蒸发热','汁专属热负荷，不再分给已分离湿渣'),stage='上游原料',site=False)
    return received


def extract(d,kind,dose):
    qty=d.batch*dose
    d.ingredient(kind,qty,{'tea':'干茶','coffee':'咖啡豆','soy':'植物蛋白'}[kind])
    roast=0.
    if kind=='coffee':
        roast=qty*d.p('coffee/moisture','fraction',[.12,.16,.22],'烘焙失重','主要按水汽，香气与挥发组分待核',['RX-MULTI'])
        d.heat+=qty*d.p('coffee/roast','MJ/kg',[1.5,3.5,8.],'烘焙热','按生豆毛量，含散热')
    dry=qty-roast
    part=d.p('extract/'+kind,'fraction',{'coffee':[.18,.25,.34],'tea':[.20,.32,.46],'soy':[.40,.62,.83]}[kind],
         '浸出比例 '+kind,'干基溶出或转移到饮料的份额，滤渣另计',['RX-MULTI','RX-PROTEIN'])
    spent=dry*(1.-part)
    trapped=spent*d.p('grounds/retained','kg/kg',[1.,2.,3.5],'渣持水','按去除的干渣，不可与溶出率重复')
    d.extra_solid+=spent+trapped
    d.r.balance(kind+'_extract',qty+trapped,dry*part+spent+trapped+roast,'kg')
    d.heat+=qty*d.p('extract/supplement','MJ/kg',[.4,1.7,5.6],'浸提附加热','仅计主线加热外额外循环损失和滤渣热')
    d.r.meter('extracted_'+kind,dry*part,'kg')
    d.r.meter('grounds_water',trapped,'kg')
    return dry*part,trapped


def sugar(d,values,key):
    if d.spec['zero']or d.path=='nonsugar':return 0.
    if d.spec['lean']:values=[v*.45 for v in values];key+='/reduced'
    q=d.p('sugar/'+key,'kg/kg',values,'外加糖 '+key,'按调配液毛量，缺配料比例，未把果汁天然糖再列为外加糖',['RX-BLEND','RX-TEA'])*d.batch
    d.ingredient('sugar',q,'糖')
    return q


def grain(d,fraction=1.):
    b=d.batch*fraction;r=d.r
    amount=b*d.p('grain/input','kg/kg',[.06,18935./140000.,.22],'谷物投料','燕麦饮工程量，杂粮和浓浆的代表性未知',['kernels'])
    dry=amount*d.p('grain/dm','fraction',[.81,.88,.94],'谷物原料干分','采购水分待查。上游强度用干基',['crop_exp'])
    d.inputs+=amount
    d.take('grain_cereal',dry,'oat_dm','上游原料','谷物')
    d.haul('grain_road',amount)
    wet=amount*d.p('grain/reject','kg/kg',[.15,15332./42803.,.62],'滤渣湿质量比','公示三类工艺的总湿渣比，非单线实测',['kernels'])
    trapped=wet*d.p('grain/moisture','fraction',[.65,.675,.70],'湿渣含水率','过滤与离心后含水',['kernels'])
    retained=dry-(wet-trapped)
    r.guard('nonnegative_extract',retained,0.,None)
    r.balance('grain_dry',dry,retained+(wet-trapped),'kg')
    r.meter('grain_wet',amount,'kg');r.meter('grain_retain',retained,'kg')
    r.meter('grain_water',trapped,'kg');r.meter('grain_cake',wet,'kg')
    d.extra_solid+=wet
    # Assign the water present in the incoming cereal to the retained slurry.
    total=amount-(wet-trapped)
    r.balance('grain_hydration',amount+trapped,total+wet,'kg')
    oil=b*d.p('grain/oil','kg/kg',[0.,3500./140000.,.045],'植物油添加量','菜籽油代理，乳化及品种待核',['kernels','oilseed'])
    d.ingredient('rapeseed_oil',oil,'油脂')
    d.power('mill',amount*d.p('grain/mill','kWh/kg',[.025,.12,.4],'清理磨浆分离','谷物湿基，酶解和离心服务待核',['kernels']))
    d.heat+=b*d.p('grain/holding','MJ/kg',[.01,.038,.10],'糖化酶解保温','计主线升温以外的额外损失，酶用量待核',['kernels'])
    return total+oil,trapped


def build(d):
    from .dairy import milk
    b=d.batch;r=d.r;k=d.route
    beverage=k not in WATER
    mix=0.;trapped=0.;gas=0.
    if k in JUICE:
        share=d.spec['fruit_share']
        if share is not None:
            frac=d.fact('fruit_share','名称汁占比',share,'fraction','按标签百分数作质量比例近似，未确认体积分数')
        elif k in ('juice','pressed'):frac=1.
        else:frac=d.p('juice/'+k,'fraction',[.01,.035,.10]if k=='fruittea'else [.05,.12,.35],
               '汁含量 '+k,'单倍汁质量比例，风味描述不等于实测',['RX-BLEND','RX-TEA'])
        r.guard('fruit_content',frac,0.,1.)
        r.meter('single_strength',b*frac,'kg')
        mix+=fruit(d,b*frac)
    if k=='grain':mix,trapped=grain(d)
    if k in ('tea','fruittea','milktea','coffee','latte','grainlatte','plant','herbal') and not(k=='plant' and d.spec.get('botanical')=='coconut'):
        kind='soy'if k=='plant'else 'coffee' if k in ('coffee','latte','grainlatte')else 'tea'
        brew={'coffee':[.012,.026,.05],'tea':[.003,.006,.01625],'soy':[.018,.03,.060]}[kind]
        grams=d.p('dose/'+kind,'kg/kg',brew,'提取原料投料 '+kind,'按毛批量，异厂年用量只锚定数量级',['RX-TEA','RX-MULTI','RX-PROTEIN'])
        extract_mass,trapped=extract(d,kind,grams)
        mix+=extract_mass
        if k=='plant' and d.spec.get('botanical')!='soy':
            fat=b*d.p('plant/coconut','kg/kg',[0.,.015,.05],'植物饮料椰肉当量','混合植物饮料情景，未证明椰肉配比')
            d.ingredient('coconut',fat,'植物蛋白')
            mix+=fat
    if k=='plant' and d.spec.get('botanical')=='coconut':
        fat=b*d.p('plant/pulp','kg/kg',[.04,.11,.25],'椰肉投料当量','按原料湿当量，实际用浆或粉及压榨渣另核')
        d.ingredient('coconut',fat,'植物蛋白');mix+=fat
    if k=='grainlatte':
        frac=d.p('coffee/grain','fraction',[.25,.55,.82],'谷物基底占比','以燕麦饮结算基料，产线混合比例需工单')
        if d.path=='mixed':
            raw=frac*d.p('coffee/rawshare','fraction',[.20,.42,.75],'混合基底的乳量分数','检验存在生乳的竞争解释，非标签认定')
            milk(d,raw*b);mix+=raw*b;frac=frac-raw
        liquid,wet=grain(d,frac);mix+=liquid;trapped+=wet
    if k in ('latte','milktea'):
        volume=b*d.p('milk/add/'+k,'kg/kg',[.12,.31,.62]if k=='latte'else [.06,.20,.42],
                '原乳添加量','液态奶情景，乳粉、奶精及复配脂肪待查',['RX-PROTEIN'])
        milk(d,volume);mix+=volume
    if k in ('carbonated','sparkling_water'):
        incoming=b*d.p('gas/add','kg/kg',[.00205,.005,.0085],'充气量','按采购总气量，组分未作原料负担分配',['RX-BLEND'])
        released=incoming*d.p('gas/lost','fraction',[.03,.10,.24],'碳酸化损失','假设化石来源，瓶内部分留在厂门')
        d.take('gas_vent',released,'vent','制造','充气')
        d.power('gas_delivery',incoming*d.p('gas/liquefy','kWh/kg',[.10,.16,.50],'外购气液化','净化、液化与压缩，外购端用电',['background/co2']),'上游原料',site=False)
        d.haul('gas_road',incoming,'misc');d.inputs+=incoming
        mix+=incoming-released
        r.meter('gas_purchased',incoming,'kg')
        r.balance('carbonation',incoming,released+(incoming-released),'kg');r.meter('retained_gas',incoming-released,'kg')
    if k in ('fruitdrink','fruittea','milktea','functional','flavoured','carbonated','plant','latte','grainlatte','grain','waterice','herbal') or d.path=='sweet':
        sugar_dose=[.10,.17,.25]if k=='waterice'else [0.,.008,.045]if k=='grain'else [.065,.103,.132]if k=='carbonated'else [.0,.038,.075]if k in ('latte','flavoured','grainlatte')else [.016,.055,.09]
        mix+=sugar(d,sugar_dose,k)
    if k in ('fruitdrink','fruittea','milktea','functional','flavoured','carbonated','plant','latte','grainlatte','grain','waterice','herbal'):
        aux=b*d.p('flavour/'+('nonsugar'if d.path=='nonsugar'or d.spec['zero'] else 'usual'),'kg/kg',
              [.0005,.002,.006]if d.path=='nonsugar'or d.spec['zero']else [.0003,.0015,.005],
              '调味及功能辅料','高倍甜味剂、酸、盐及强化剂统用复合代理',['RX-BLEND'])
        d.ingredient('minor',aux,'辅料','additive',leg='misc');mix+=aux
    blending=b-mix
    r.guard('water_input',blending,0.,None)
    r.balance('blend',mix+blending+trapped,b+trapped,'kg')
    water(d,blending+trapped,'membrane'if k=='purified'else'raw'if not beverage else 'drink',solid_loss=k=='waterice')
    if beverage or k=='sterile':
        name='low'if k in ('carbonated','flavoured')else 'milk' if k in ('milktea','latte','plant','grain','grainlatte')else 'high'
        z={'low':[20.,42.,75.],'milk':[85.,115.,140.],'high':[72.,95.,128.]}[name]
        target=d.p('drinks/temperature/'+name,'degC',z,'工艺热端 '+name,'常温到热处理温度，冷灌装与无菌路线待核',['RX-MULTI'])
        thermal(d,target,20.,b,.00418,name='drinks',homogenise=k in ('latte','milktea','plant','grain','grainlatte'),extra_cold=d.spec['cold'])
    if k=='waterice':
        # Latent heat of actual frozen water plus sensible cooling upstream of hardening.
        frozen=blending*d.p('waterice/fraction','fraction',[.65,.8,.94],'水冰凝固比','按水分中的凝固份额估计，糖度和温度影响未核',['ice'])
        latent=frozen*.334
        sensible=b*d.p('waterice/sensible','MJ/kg',[.093,.116,.15],'冰品显热负荷','常温至冻结点和硬化终温，不与上游冷却至常温重复',['ice'])
        cop=d.p('waterice/COP','ratio',[1.1,1.8,2.6],'低温制冷性能','低蒸发温度与压缩机工况，另核隧道与硬化时间',index=2-d.i)
        d.power('water_ice',(latent+sensible)/(cop*3.6))
        r.meter('frozen_mass',frozen,'kg')
    line='membrane' if k=='purified'else 'plain'if not beverage else 'extract' if k in ('coffee','tea','fruittea','latte','milktea','herbal','grain','grainlatte')else 'blend'
    rates={'membrane':[.008,.017,.035],'plain':[.006,.013,.027],'extract':[.014,.026,.056],'blend':[.008,.022,.045]}
    d.power('factory',b*d.p('drive/'+line,'kWh/kg',rates[line],'生产线驱动 '+line,
             '传动、过滤、调配、灌装等。另计专用供热、购水、泵送、成型和制冷',['RX-TEA','RX-MULTI']))

