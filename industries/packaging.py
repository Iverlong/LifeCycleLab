"""Piece accounting: net pack, reject, formation service, inward freight, and scrap custody."""
from .profile import WATER,DRY
from core.contract import require

MATERIAL={'pet':'plastic','hdpe':'plastic','resinfilm':'plastic','glass':'glass',
          'carton':'paper','metal':'metal','can':'metal'}


def packing(d):
    j=d.j;r=d.r;s=d.spec;k=s['pack'];route=d.route
    def p(n,u,v,label,why,refs=(),index=j):
        return d.p('pack/'+n,u,v,label,why,refs,index=index)
    solid=route in DRY
    # Explicitly enumerate the unit count implied by an otherwise unlabelled reference.
    if s['explicit']:
        each=d.output if solid else d.volume
        count=1.
    elif 'single'in s:
        linked='listed/'+d.item.key+'/'+s['version']
        d.book.parameter(linked,s['single_unit'],[s['single']]*3,'补充单件量',s['underlying'],'E3',
                         '同名补充记录仅作替代工况，保留原参考量',role='proxy')
        qty=r.p(linked,s['single_unit'])
        if s['single_unit']=='L':
            count=d.volume/qty
        else:count=d.output/qty
        each=(d.output if solid else d.volume)/count
    else:
        volumes={'laminate':[.2,.25,1.],'freshbox':[.2,.5,1.],'bag':[.10,.25,.5],
            'tin':[.4,.8,1.2],'cup':[.10,.18,.32],'glass':[.25,.5,.75],'can':[.25,.33,.5],
            'hdpe':[.25,.5,1.],'pet':[.3,.5,1.]}
        each=d.p('format/unknown/'+k+('/mass' if solid else '/volume'),'kg'if solid else'L',volumes[k],
             '单件参考量 '+k,'缺少明确单件规格，主场景固定中点，独立检验替代容量。',index=1,
             prompt='取得带容量、净含量和日期的单件照片与箱规。')
        count=(d.output if solid else d.volume)/each
    r.guard('container',each,.001,1000.)
    r.balance('pack_count',count*each,d.output if solid else d.volume,'kg'if solid else 'L')
    r.meter('units',count,'piece')
    scrap=p('reject','fraction',[.003,.01,.03],'包材报废率','按购入质量计算，净交付与不合格品分别列')
    r.guard('reject',scrap,0.,.3)
    scaling=p('shape','power',[.55,2./3.,.85],'瓶型缩放幂','等形面积比例为2/3，厚度、强度与模具另查')
    amounts={'plastic':0.,'paper':0.,'metal':0.,'glass':0.}
    gross=0.;discard=0.;net=0.;forming=0.;film=0.;inboard=0.;total_body=0.
    def mat(tag,qty,f,service='主容器',*,shape=False):
        nonlocal gross,discard,net,forming,film,inboard,total_body
        q=qty*count/1000.;buy=q/(1.-scrap)
        d.take('pack_'+tag,buy,f,'包材',service)
        gross+=buy;discard+=buy-q;net+=q;amounts[MATERIAL[f]]+=buy
        if service=='主容器':total_body+=q
        if shape:forming+=buy
        if f=='resinfilm':film+=buy
        if tag=='barrier':inboard+=buy
        r.balance('pack/'+tag,buy,q+buy*scrap,'kg')
        r.meter('pack_net/'+tag,q,'kg')
        return buy
    outer=[0.,13.,25.]
    if k in ('pet','hdpe'):
        bulk=bool((s['explicit']and s['amount']>5.)or ('single'in s and s['single']>5.))
        family='large'if bulk else ('water'if route in WATER else 'standard')
        weight={'large':[200.,305.,490.],'water':[11.,15.,29.],'standard':[14.,21.,35.]}[family]
        ref=18. if bulk else .5
        if k=='hdpe' and not bulk:weight=[16.,28.,49.]
        mass=p('body/'+k+'/'+family,'g',weight,'瓶身净重 '+family,
                '按参考容量的工程包络。只代表结构假设，需分离瓶身、盖、套标称量。')*(each/ref)**scaling
        mat('bottle',mass,k,shape=True)
        mat('cap',p('closure/'+family,'g',[6.,11.,20.]if bulk else [1.1,1.9,3.1],
                    '瓶盖净重','每件恒定一个盖'), 'hdpe','封口及标识',shape=True)
        mat('wrap',p('wrap/'+family,'g',[1.,3.,9.]if bulk else [.25,.9,2.],
                 '标签与膜','印刷套标按薄膜代理')*(each/ref)**scaling,'resinfilm','封口及标识')
        if bulk:outer=[0.,0.,0.]
    elif k=='glass':
        mat('glass',p('glass','g',[195.,310.,530.],'玻璃净重','按半升单次使用玻璃瓶，无回瓶抵扣')*(each/.5)**scaling,'glass')
        mat('closure',p('glass_seal','g',[1.5,2.8,6.],'封口净重','外购复合盖按HDPE近似'),'hdpe','封口及标识',shape=True)
        mat('mark',p('glass_mark','g',[.3,1.,2.],'标签','外购薄膜类标签'),'resinfilm','封口及标识')
        outer=[8.,25.,50.]
    elif k in ('can','tin'):
        baseline=.4022 if k=='can' else .8
        a=p('metal/'+k,'g',[9.,12.99,18.]if k=='can' else [55.,105.,185.],'含盖金属容器','按成品罐购入。罐头材料未确认，厚罐用金属罐工艺类比',['AL21'])
        mat('metal',a*(each/baseline)**scaling,'can')
    elif k in ('laminate','freshbox'):
        g=p('box/'+k,'g',[6.,10.,16.],'纸盒层压材料','参考单件0.25 L或kg，不含外箱',['liquid_pack'])*(each/.25)**scaling
        foil=p('al_fraction','fraction',[.03,.05,.07],'铝质量占比','常温无菌复合盒的阻隔层',['liquid_pack']) if k=='laminate'else 0.
        board=p('fibre','fraction',[.7,.75,.8],'纸基质量占比','无菌包装重量份额',['liquid_pack'])
        r.guard('nonnegative_liner',1.-board-foil,0.,1.)
        mat('paper',board*g,'carton');mat('liner',(1.-board-foil)*g,'resinfilm')
        if k=='laminate':
            alu=mat('barrier',foil*g,'metal')
            d.power('foil_mill',alu*p('foil_kWh','kWh/kg',[.4,1.,3.],'轧制用电','铝箔轧制及加工假设'),'包材',site=False)
        d.power('lamination',g*count/(1000.*(1.-scrap))*p('laminate','kWh/kg',[.12,.4,1.],
             '淋膜以外复合用电','另算板材、挤膜、金属层。印刷油墨与黏合剂待核。'),'包材',site=False)
        r.balance('laminate',g*count/1000.,net,'kg')
    elif k=='cup':
        mat('cup',p('cup','g',[4.,8.,15.],'塑杯','按0.18 L杯，PP以HDPE代替')*(each/.18)**scaling,'hdpe',shape=True)
        mat('seal',p('seal','g',[.2,.55,1.2],'封口膜','未辨识镀铝')*(each/.18)**scaling,'resinfilm','封口及标识')
    elif k=='bag':
        mat('bag',p('bag','g',[1.5,3.5,8.],'袋膜净重','按0.25 kg或L复合袋，未确定阻隔层')*(each/.25)**scaling,'resinfilm')
    else:raise ValueError('unsupported container')
    if any(outer):
        mat('outer',p('case/'+k,'g',outer,'外箱摊量','半升或半公斤时每件纸箱，低端无纸箱')*(each/.5)**scaling,'carton','外箱')
    if k in ('pet','hdpe','glass','cup'):
        injection=p('inject','kWh/kg',[.42,.46,.5],'注塑单位电耗','不含吹瓶，HDPE和杯子作类比',['INJ'])
        d.power('molding',forming*injection,'包材',site=(d.path!='purchased'and k not in ('cup','glass')))
        if k in ('pet','hdpe'):
            blow=p('blow','kWh/piece',[.009,.017,.031],'吹瓶电耗','参考0.50 L一件，压缩机与供气边界待查',['SBM'])
            d.power('blow',blow*(each/.5)**scaling*count/(1.-scrap),'包材',site=d.path!='purchased')
    if k not in ('can','tin'):
        d.power('film',film*p('film','kWh/kg',[.3,.6,1.2],'挤膜电力','膜料加工假设',['background/film']),'包材',site=False)
    d.power('sort',discard*p('sorting','kWh/kg',[.01,.04,.12],'报废分拣','移交后未计替代收益'),'厂废')
    d.haul('pack_in',gross,'container');d.haul('pack_out',discard,'return')
    r.balance('container',gross,net+discard,'kg')
    r.balance('pack_materials',gross,sum(amounts.values()),'kg')
    for key,q in amounts.items():r.meter(key,q,'kg')
    r.meter('pack_gross',gross,'kg');r.meter('pack_scrap',discard,'kg')
    r.meter('package_body',total_body,'kg');r.meter('dispatch_mass',d.output+net,'kg')

