"""Shared utilities and gross meter boundaries for all food technologies."""

def water(d,process,domain,*,residue=0.,separate=False,solid_loss=False):
    r=d.r;kind=d.route
    recovery={'raw':[.91,.98,.997],'membrane':[.64,.80,.9],
              'drink':[.72,.87,.96],'plant':[.82,.93,.99]}[domain]
    recovery=d.p('river/yield/'+domain,'fraction',recovery,'净水回收率 '+domain,
         '产水除膜前进水，不把循环水叠加为新水',['RX-WATER'],index=2-d.i,
         prompt='取得膜前进水、产水、反洗与浓水流量及排口归属，并按同期合格产出归一。')
    r.guard('purification',recovery,.1,1.)
    r.guard('process_water',process,0.,None)
    reject=process*(1.-recovery)/recovery
    volume=d.batch
    rates={'raw':[.035,.30,.8],'membrane':[.035,.30,.8],'drink':[.30,.85,1.8],'plant':[.45,1.4,3.25]}
    wash=d.p('washing/'+domain,'kg/kg',rates[domain],'洗水强度 '+domain,
          '含设备与场地清洁用水，按处理批量。与浓水产生和灌装损耗分列',['RX-WATER','RX-MULTI']) * volume
    loss=d.p('washing/evap','fraction',[.02,.06,.12],'洗水蒸发及带离','未计入排水比例，冷却塔与绿化用水需另查')
    r.guard('wash_loss',loss,0.,1.)
    if d.path=='reuse':
        reusable=d.p('washing/substitution','fraction',[.2,.5,.8],'可由浓水替代比例','只作为非接触面清洁上限，存在水质约束')
        reuse=reject.min(wash*reusable)
    else:reuse=0.
    net_wash=wash-reuse
    clear=reject if d.path=='separate' else 0.
    draw=process+reject+net_wash
    untreated=reject-reuse-clear
    if d.path=='public':town=net_wash
    elif domain in ('membrane','raw'):town=0.
    else:
        portion=d.p('washing/municipal/'+domain,'fraction',[0.,.09,.8],'清洗公用供水比','未知厂址供水，原配料水仍按自备水源。')
        town=net_wash*portion
    vapor=wash*loss
    pre=untreated+wash-vapor
    r.balance('wash_reuse',net_wash+reuse,wash,'kg')
    r.balance('process_boundary',draw,process+pre+clear+vapor,'kg')
    r.balance('origin',draw,town+(draw-town),'kg')
    r.guard('natural',draw-town,0.,None)
    if solid_loss:
        d.extra_solid+=d.liquid_loss
        effluent=pre+residue
    else:effluent=pre+d.liquid_loss+residue
    d.take('public',town,'water','制造','给排水')
    d.take('treatment',effluent,'effluent','厂废','给排水')
    d.power('pumping',draw*d.p('pump','kWh/kg',[.00045,.001,.002],'厂内泵送电','取水进入工厂之后的提升与净化，市政制水另外计'))
    d.power('wash_pump',reuse*.0005)
    chem=d.p('wash/agent','kg/kg',[.0004,.0012,.003],'清洗剂用量','洗水乘以NaOH有效成分比例，酸洗和消毒剂用代理',['CHEM'])*wash
    d.take('alkali',chem,'cip','制造','清洗剂')
    d.haul('cleaner_road',chem,'misc')
    heating=d.p('wash/heat','MJ/kg',[.004,.019,.075],'单位洗水有效热','仅部分热洗，清洁验证另查')
    d.heat+=wash*heating
    for k,v in dict(water=draw,municipal=town,nonmunicipal=draw-town,sewer=effluent,clear=clear,
                returned=reuse,membrane_reject=reject,batch_water=process,cleaning=wash,
                wash_evaporation=vapor).items():r.meter(k,v,'kg')


def thermal(d,target,entry,flow,cp,*,name,homogenise=False,extra_cold=False):
    delta=target-entry
    d.r.guard('heating',delta,0.,None)
    recovered=d.recovery(name)
    d.r.guard('recovery',recovered,0.,1.)
    available=flow*cp*delta
    duty=available*(1.-recovered);d.heat+=duty
    d.r.balance('recuperation',available,available*recovered+duty,'MJ')
    if homogenise:
        pressure=d.p('line/pressure','MPa',[18.,21.,25.],'均质压差','按液体密度约1 kg/L，1 MPa·L=1 kJ',['uht','ferment'])
        motor=d.p('line/motor','fraction',[.55,.72,.85],'均质泵效率','含电机与液压损失',index=2-d.i)
        d.power('homogenise',flow*pressure/(motor*3600.))
    # Reject only the residual heat after the heat exchanger; no second credit.
    cip=d.p('line/cooling','fraction',[.04,.24,.60],'余热机冷比例','先利用热回收，其余由机冷与自然散热分担')
    cooling=d.p('line/COP','ratio',[2.,3.5,5.5],'制冷性能系数','蒸发温度与机型不明',index=2-d.i)
    d.power('cooling',duty*cip/(cooling*3.6))
    if extra_cold:
        dwell=d.p('line/dwell','day',[.2,1.,3.],'厂内冷藏时长','仅灌装到出厂，终端冷柜和消费者冷藏不在内')
        load=d.p('line/hold','kWh/kg/day',[.002,.009,.035],'厂内冷库强度','保温及周转载荷，非瞬时降温负荷')
        d.power('storage',d.output*dwell*load)
    d.r.meter('heating_before_recovery',available,'MJ')

