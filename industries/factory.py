"""Shared food-plant services. Units at the recipe boundary are kg, kWh, MJ and tkm."""
from core.contract import Axis,require,tag
from core.model import Library,Recipe
from .profile import MILKY,JUICE,WATER,DRY,DAIRY

LEVELS=('lean','central','intense')
PACK=('light','central','heavy')

def axes(spec):
    r=spec['route']
    main=[Axis('recipe',LEVELS,'central','联动原料强度、热损失、清洗与回收，非单变量或概率分布'),
          Axis('package',PACK,'central','包装量、报废和成型服务。与饮料工艺独立取笛卡尔积。')]
    if r in JUICE:paths=('full','wet','dry','value');reason='供应商果渣移交，全部归汁、湿质量、干质量或价格比分配'
    elif r in WATER:paths=('sewer','separate','public','reuse');reason='浓水入站、清排、公用给水仅供清洗或浓水替代部分洗水'
    elif r in ('cheese','cream','butter')or spec.get('skim'):
        paths=('full','wet','dry','value');reason='副产物去向、质量及价值归属'
    elif r=='grainlatte':
        paths=('oat','mixed');reason='燕麦饮或燕麦饮与乳的混合基底，需配料标签和过敏原证明'
    elif r in MILKY:paths=('adjusted','unadjusted');reason='脂肪蛋白校正与等质量原奶两种近似'
    elif r in ('carbonated','flavoured')and not spec['zero']:
        paths=('standard','nonsugar');reason='常规加糖或可替代配方'
    elif r=='tea' and not spec['zero']:paths=('plain','sweet');reason='不从品牌推断加糖与否'
    else:paths=('usual','purchased');reason='自制容器或购入成品，成型用电进出厂表'
    if spec['pack'] not in ('pet','hdpe')and paths[0]=='usual':return main
    return main+[Axis('path',paths,paths[0],reason)]


def library(data,method):
    lib=Library(method)
    for k,v in data['sources'].items():lib.source(k,**dict(v,permission='local'))
    for k,v in data['factors'].items():lib.factor(k,**v)
    return lib


class Process:
    def __init__(self,lib,item,point,spec):
        self.spec=spec;self.route=spec['route'];self.item=item
        self.book=lib;self.r=Recipe(lib,item,point);self.point=point
        self.i=LEVELS.index(point['recipe']);self.j=PACK.index(point['package'])
        self.path=point.get('path','usual')
        self.direct_power=0.;self.heat=0.;self.unassigned_heat=0.;self.shipping=0.;self.inputs=0.;self.extra_solid=0.
        self.co=0.;self.raw_milk=0.;self.vent=0.;self.materials={}
        self.external_water=0.;self.external_sewer=0.
        self.treatment_water=0.;self.other_loss=0.;self.milk_vapour=0.
        self.liquid_loss=0.;self.other_wastewater=0.
        self.has_milk=self.route in MILKY
        # A named piece or a proxy per unit mass/volume. Never infer unit count from the catalog length.
        self.amount=self.fact('reference','净含量或参考量',spec['amount'],item.equivalent_unit,'单行原始功能量')
        if self.route in WATER:rho=1.
        elif self.route in DRY:
            rho=self.p('density/'+self.route,'kg/L',dict(frozen=[.42,.62,.88],powder=[.36,.55,.8],
                cheese=[.96,1.04,1.15],cream=[.96,1.,1.03],butter=[.87,.91,.95],waterice=[.75,.92,1.05])[self.route],'体积质量','冻结含气量、散装密度或乳脂比例待核')
        elif self.route in MILKY:rho=self.p('density/milk','kg/L',[1.015,1.03,1.05],'含乳饮品密度','总固形物与温度代理')
        else:rho=self.p('density/drink','kg/L',[1.,1.025,1.065],'液体密度','含糖量与工艺温度未锁定')
        if item.equivalent_unit=='kg':self.output=self.amount;self.volume=self.output/rho
        else:self.volume=self.amount;self.output=self.volume*rho
        loss=self.p('process/loss/'+('water'if self.route in WATER else 'other'),'fraction',
             [.002,.008,.02]if self.route in WATER else [.005,.015,.04],'不合格品率','含灌装、调试和过程损失，成品损失与包材破损分别计')
        self.r.guard('loss',loss,0.,.25)
        self.batch=self.output/(1.-loss)
        self.liquid_loss=self.batch-self.output
        self.r.meter('product',self.output,'kg')
        self.r.meter('volume',self.volume,'L')
        self.r.meter('batch',self.batch,'kg')
        self.r.balance('product',self.batch,self.output+self.liquid_loss,'kg')
    def p(self,k,u,v,label,why,refs=(),*,index=None,grade='E5',prompt=None):
        idx=self.i if index is None else index
        refs=list(refs or ['design'])
        if grade=='E5'and 'design'not in refs:refs.append('design')
        self.book.parameter(k,u,v,label,refs,grade,why,prompt=prompt,role='engineering' if grade!='E5' else 'assumption')
        return self.r.p(k,u,idx)
    def fact(self,k,label,v,unit,why):
        key='basis/'+self.item.key+'/'+k
        self.book.parameter(key,unit,[v]*3,label,self.item.sources,'D'if self.spec['explicit']else'E5',why,
                        role='observed'if self.spec['explicit']else'assumption')
        return self.r.p(key,unit)
    def take(self,key,x,f,group,service,unit='kg'):
        self.r.flow(key,x,unit,f,group,service)
    def power(self,k,x,stage='制造',*,site=True):
        self.take(k,x,'power',stage,'电力','kWh')
        if site:self.direct_power+=x
    def haul(self,k,x,segment='ingredient',extra=1.):
        z={'ingredient':[50.,400.,1400.],'container':[30.,250.,1000.],'misc':[50.,600.,2000.],
           'return':[10.,45.,180.],'fresh':[20.,80.,350.],'chilled':[30.,180.,550.]}[segment]
        km=self.p('road/'+segment,'km',z,'公路里程 '+segment,'单程到厂，未证运输方式、产销地或装载率，废物为外运')
        q=x*km/1000.*extra
        self.shipping+=q
        self.take(k,q,'freight','运输','运输','tkm')
    def ingredient(self,k,x,service,material=None,*,leg='ingredient',ratio=1.,chilled=False):
        self.take(k,x*ratio,material or k,'上游原料',service)
        multiplier=self.p('truck/refrigerated','ratio',[1.,1.18,1.45],'冷藏运输倍率','干线运输额外压缩机燃料假设') if chilled else 1.
        self.haul(k+'_road',x*ratio,leg,multiplier)
        self.inputs+=x
    def recovery(self,purpose):
        return self.p('recovery/'+purpose,'fraction',[.30,.65,.85],'显热回收 '+purpose,
                '回收越高外需越低。热交换与卫生要求待核。',index=2-self.i)
    def coproduct(self,a,b,da,db,what):
        # Split only joint inputs, never downstream packaging or the plant's gross physical meters.
        self.co+=b
        if self.path=='wet':return a/(a+b)
        if self.path=='dry':return a*da/(a*da+b*db)
        if self.path=='value':
            rel=self.p('relative_value/'+what,'ratio',[.01,.05,.35],'副产售价比 '+what,'同厂未税出厂价比，待查联产品客户和价格')
            return a/(a+b*rel)
        return 1.
    def gas(self,key,heat,stage='制造',site=True):
        efficiency=self.p('fuel/thermal_efficiency','fraction',[.80,.90,.95],'含管损锅炉效率','天然气低位热值到有效热',['background/heat'],index=2-self.i)
        self.r.guard('efficiency/'+key,efficiency,.2,1.)
        fuel=heat/efficiency
        self.take(key+'_supply',fuel,'gas_supply',stage,'供热','MJ')
        self.take(key+'_burn',fuel,'gas_burn',stage,'供热','MJ')
        if site:
            self.r.meter('fuel',fuel+self.unassigned_heat/efficiency,'MJ')
            self.r.meter('useful_heat',heat+self.unassigned_heat,'MJ')
    def refrigerate(self):
        # Effective installed charge per tonne per year, independent of throughput data at a named facility.
        service='low' if self.route in WATER else ('cold' if self.spec['cold']else 'typical')
        scale={'low':[.02,.3,3.],'typical':[.04,.75,7.5],'cold':[.15,2.,20.]}[service]
        charge=self.p('cooling/charge/'+service,'g/t',scale,'等效制冷剂充注强度','设备铭牌充注克数除实际年产吨数，按档假设',['IPCC79'])*self.output/1.e6
        leak=self.p('cooling/leak','fraction',[.07,.16,.25],'年运行逸散率','工业制冷范围',['IPCC79'])
        life=self.p('cooling/life','year',[15.,20.,30.],'使用年限','年化初充与报废，同稳态设备群',['IPCC79'],index=2-self.i)
        fill=self.p('cooling/fill','fraction',[.005,.015,.03],'充注损失','按年摊销',['IPCC79'])
        end=self.p('cooling/disposal','fraction',[.025,.2,.8],'处置逸散','报废余量乘未回收比例的合并压力',['IPCC79'])
        annual=charge*(leak+(end+fill)/life)
        self.take('refrigerant_make',charge*(leak+(1.+fill)/life),'make','制造','制冷剂')
        self.take('refrigerant_leak',annual,'leak','制造','制冷剂')
        self.r.meter('coolant',annual,'kg')
    def finish(self):
        self.gas('site',self.heat)
        self.refrigerate()
        if not isinstance(self.extra_solid,float) or self.extra_solid:
            self.take('organics',self.extra_solid,'waste','厂废','有机残渣')
            self.haul('organics_road',self.extra_solid,'return')
        self.r.meter('supplier_water',self.external_water,'kg')
        self.r.meter('supplier_sewer',self.external_sewer,'kg')
        self.r.meter('organic_residue',self.extra_solid,'kg')
        self.r.meter('joint_output',self.co,'kg')
        self.r.meter('raw_milk',self.raw_milk,'kg')
        self.r.meter('plant_electricity',self.direct_power,'kWh')
        self.r.meter('food_inputs',self.inputs,'kg')
        self.r.meter('freight',self.shipping,'tkm')
        return self.r.finish()

