"""Observable attributes only. Brands, record order and enterprise IDs must not select technology."""
from __future__ import annotations
import re,unicodedata
from dataclasses import dataclass,asdict
from core.contract import Item,require,ContractError,convert,tag


def text(s):
    return unicodedata.normalize('NFKC',str(s or '')).strip().lower()


def field(data,*names):
    return ' '.join(text(data.get(k))for k in names if data.get(k))


def detect(route_words,category,mode='auto'):
    a=route_words;combined=a+' '+category
    def has(pattern):return bool(re.search(pattern,a,re.I))
    def group(pattern):return bool(re.search(pattern,combined,re.I))
    # Specific physical forms take precedence over marketing descriptions.
    if group(r'乳粉|奶粉|milk powder|powdered milk|婴幼儿配方|infant formula'):return 'powder'
    if has(r'水冰|雪泥|棒冰|冰棍|冰棒|sorbet|water ice') and not has(r'乳冰|奶冰|乳味|奶味|含乳|奶粉|牛乳|奶油|milk ice'):return 'waterice'
    if group(r'冰淇淋|雪糕|冰激凌|冰棍|冰棒|棒冰|乳冰|奶冰|milk ice|ice.?cream|冷冻饮品|冷饮类'):return 'frozen'
    if has(r'奶油奶酪|稀奶油干酪|cream cheese'):return 'cheese'
    if has(r'(?:原味|淡味|有盐|无盐)?黄油|\bbutter\b')and not has(r'黄油味|黄油饼|花生酱|peanut butter'):return 'butter'
    if has(r'稀奶油|淡奶油|鲜乳脂|whipping cream|heavy cream'):return 'cream'
    if group(r'奶酪|干酪|芝士棒|cheese'):return 'cheese'
    if has(r'燕麦|\boat\b') and group(r'拿铁|摩卡|咖啡|latte|mocha|coffee'):return 'grainlatte'
    if group(r'谷物饮[品料]|燕麦乳|燕麦奶|燕麦饮|谷物浓浆|oat (drink|milk|beverage)'):return 'grain'
    if group(r'植物饮料|花茶植物|草本饮|花果茶|药食同源饮')or has(r'玫瑰茶|菊花茶|甘草水'):return 'herbal'
    if has(r'乳酸菌果茶|乳酸菌茶饮'):return 'fruittea'
    if group(r'奶茶|茶拿铁|milk tea|奶绿|奶红'):return 'milktea'
    if group(r'咖啡|拿铁|美式|coffee|espresso|latte'):
        return 'latte' if has(r'拿铁|摩卡|卡布|奶咖|乳咖|latte|mocha|cappucc') else 'coffee'
    if group(r'乳酸菌饮[品料]|含乳饮[品料]|调制乳|牛奶饮[品料]|双蛋白饮品|风味奶|风味乳饮|乳饮[料品]|乳味饮|酸乳饮|milk drink|milk beverage|dairy drink'):return 'milkdrink'
    if group(r'发酵乳|酸奶|酸牛奶|酸乳|优酪乳|yogh?urt|fermented milk|kefir'):return 'fermented'
    if group(r'豆奶|豆乳|椰奶|椰汁|植物蛋白|燕麦奶|植物奶|soy.?milk|plant.?based'):return 'plant'
    if group(r'巴氏|低温鲜|鲜牛奶|鲜奶|pasteuri[sz]ed|fresh milk'):return 'pasteurized'
    if group(r'牛奶|纯牛乳|纯奶|液态乳|鲜牛乳|灭菌乳|常温奶|液态奶|白奶|uht|whole milk|skim milk|牛乳|\bmilk\b'):return 'milk'
    if group(r'矿泉水|天然矿物质水|mineral water'):
        return 'sparkling_water' if has(r'含气|充气|带气|sparkling')else 'mineral'
    if group(r'纯净水|纯水|蒸馏水|purified water|distilled water'):return 'purified'
    if has(r'苏打.*水饮|气泡.*水饮|风味.*水饮'):return 'flavoured'
    if group(r'饮用天然|天然[山]?泉水|天然水|包装饮用水|饮用水|瓶装水|饮用.*水源|spring water|packaged water|bottled water'):
        return 'sterile' if has(r'灭菌|高温')else 'water'
    if group(r'碳酸|含气|充气|汽水|气泡|苏打|\bcola\b|可乐型|sparkling|carbonated|\bsoda\b'):return 'carbonated'
    if group(r'茶饮|乌龙|红茶|绿茶|普洱|龙井|茉莉花茶|茶类|\btea\b'):
        return 'fruittea' if has(r'果味|果汁|柠檬|桃味|柚|fruit|lemon') else 'tea'
    if group(r'果蔬汁|蔬菜汁|果汁|汁饮料|鲜榨|nfc|果味饮|juice|nectar'):
        if has(r'鲜榨|非浓缩|nfc|not from concentrate'):return 'pressed'
        if has(r'100\s*%|纯果汁|纯橙汁'):return 'juice'
        return 'fruitdrink'
    if group(r'功能饮|运动饮|营养素饮|电解质|维生素水|能量饮|sports drink|energy drink|functional'):return 'functional'
    if group(r'风味[水饮]|调味水|果水.*饮|维生素水|flavou?red water|其他饮[料品]|软饮|soft drink'):return 'flavoured'
    if mode=='dairy' and group(r'奶制品|乳制品|dairy'):return 'dairy_unresolved'
    return None


DAIRY=frozenset(('milk','pasteurized','fermented','cheese','powder','frozen','cream','butter','milkdrink'))
DRY=frozenset(('powder','cheese','frozen','cream','butter','waterice'))
WATER=frozenset(('water','mineral','purified','sterile','sparkling_water'))
JUICE=frozenset(('juice','pressed','fruitdrink','fruittea'))
COLD=frozenset(('pasteurized','fermented','cheese','frozen','cream','butter','waterice'))
MILKY=DAIRY|{'latte','milktea'}
NUM=r'(\d+(?:[.]\d+)?)'
SIZE=re.compile(r'(?<![\d.])'+NUM+r'\s*(毫升|毫陞|ml|升|l|公斤|千克|kg|克|g)(?![a-z/]*(?:蛋白|糖|脂肪)|[a-z])',re.I)
UNITS={'毫升':'mL','毫陞':'mL','升':'L','ml':'mL','l':'L','g':'g','克':'g','千克':'kg','公斤':'kg','kg':'kg'}
SLOTS={'mL':['net_volume_ml','volume_ml','net_content_ml'],'L':['net_volume_l'],
       'g':['net_weight_g','net_mass_g','weight_g','net_content_g'],'kg':['net_weight_kg']}


def size(row):
    f=row['fields'];points=[]
    for u,keys in SLOTS.items():
        for key in keys:
            s=text(f.get(key))
            if not s or s in ('未知','不详','na','n/a','null','未披露','待核','-'):continue
            if re.fullmatch(NUM,s):points.append((float(s),u,key))
            else:
                parts=SIZE.findall(s)
                if not parts:return None,None,'无法解析规格'
                points.extend((float(a),UNITS[b],key)for a,b in parts)
    x=field(f,'net_content_value','net_content_unit')
    for key,s in [('net_content',field(f,'net_content','package_size','size','specification','spec')),
                  ('value',x),('name',text(row['name']))]:
        # Exclude concentration and nutrient declarations.
        s=re.sub(NUM+r'\s*(?:mg|g|克|毫克)\s*(?:/|每)\s*(?:\d+)?\s*(?:ml|l|g|kg|毫升|升|克|千克)',' ',s)
        s=re.sub(r'每\s*\d+\s*(?:ml|g|克|毫升)',' ',s)
        s=re.sub(r'(?:脂肪|蛋白质?|含糖|糖|钙|乳糖|添加|蔗糖|纤维)\s*[:>=≥]?\s*\d+(?:\.\d+)?\s*(?:g|克|mg|毫克)',' ',s)
        for a,b in SIZE.findall(s):points.append((float(a),UNITS[b],key))
    values={}
    for a,b,k in points:
        if a<=0:return None,None,'非正规格'
        target='L'if b in ('mL','L')else 'kg'
        values.setdefault((round(convert(a,b,target),9),target),k)
    if not values:return None,None,'未标明单件净量'
    if len(values)>1:return None,None,'多规格或矛盾'
    (v,u),source=next(iter(values.items()))
    return v,u,source


def package(s,route,declared=''):
    # An explicit package form has precedence over a family description. It does not prove the material.
    if declared:
        typ,reason=package(declared,route)
        if reason=='标识推断':return typ,reason
        if '纸基'in declared:return 'laminate','结构代理'
        if route=='powder' and '罐'in declared:return 'tin','结构代理'
        if route=='fermented' and re.search(r'桶装|罐装',declared):return 'cup','结构代理'
        if route not in DRY and re.search(r'迷你罐|摩登罐|罐装|^罐$',declared):return 'can','结构代理'
        if route not in DRY and re.search(r'^盒$|盒装',declared):return 'freshbox'if route=='pasteurized'else 'laminate','结构代理'
        if declared in ('瓶','瓶装'):return ('hdpe' if route in ('milk','pasteurized')else 'pet'),'结构代理'
    if '屋顶包'in s:return 'freshbox','标识推断'
    for pattern,k in [(r'玻璃|glass','glass'),(r'铝罐|易拉罐|易开罐|听装|铝制罐|铝瓶|\bcan(s)?\b','can'),
            (r'铁罐|钢罐|马口铁|metal tin','tin'),(r'pet|塑料瓶|聚酯瓶','pet'),(r'hdpe|pe瓶','hdpe'),
            (r'袋装|自立袋|软袋|塑料袋|枕包|袋奶|袋$|pouch','bag'),(r'无菌砖|利乐|砖包|纸盒|纸包|盒装|carton|tetra','laminate'),
            (r'杯装|塑杯|小杯|杯$|yogurt cup','cup')]:
        if re.search(pattern,s):return k,'标识推断'
    return (dict(fermented='cup',milk='laminate',pasteurized='freshbox',milkdrink='laminate',
        cream='laminate',cheese='bag',powder='tin',frozen='bag',butter='bag',waterice='bag').get(route,'pet'),'容器代理')


def spec(row,mode='auto'):
    f=row['fields'];title=text(row['name']);cat=text(row['group'])
    # Broad family text can supply a technology class. It cannot assert a
    # specific flavour, pack form or nutrient restriction for each member.
    s=title+' '+field(f,'variant','flavor','product_type','product_series','product_line')
    category=cat+' '+field(f,'family','subcategory','sub_category','product_family')
    route=detect(s,category,mode)
    if not route or route=='dairy_unresolved':raise ContractError('未识别可验证的产品工艺，需品类或原料信息')
    industry='dairy' if route in DAIRY else 'beverage'
    if mode not in ('auto',industry,'food'):raise ContractError('产品不属于所选适配范围')
    q,u,why=size(row)
    material=s+' '+field(f,'packaging','packaging_type','package_type','pack_type','package_material','material','specification','spec')
    pack,pwhy=package(material,route,field(f,'packaging','packaging_type','package_type','pack_type','package_material'))
    explicit=u is not None
    if not explicit:
        u='kg'if route in DRY or route=='fermented' else 'L'
        q=1.
    flags=[]
    if not explicit:flags.append(why)
    if pwhy!='标识推断':flags.append(pwhy)
    if not row['annual']:flags.append('年度单品覆盖未确认')
    if row['level']in ('系列','品类','family','category'):flags.append('可能与细项重叠')
    if re.search(r'\d\s*[x×*]\s*\d|组合装|多联包|整箱',material):flags.append('按单件或内容量建模，组合包装另核')
    if row['unavailable']:flags.append('部分引用不可用')
    if route in ('cream','powder','cheese','frozen','butter'):flags.append('细分配料或联产品未证')
    if route=='grainlatte':flags.append('燕麦基底与生乳并存与否待核，分开计算乳配料竞争方案')
    if route=='grain':flags.append('燕麦工艺类比，其他谷物、坚果和浓浆的干物与配料未核')
    if route=='herbal':flags.append('以干茶浸提代替草本植物，不证明原料或甜味配比')
    if route=='waterice':flags.append('以不含乳的水冰作条件情景，乳脂和果料需按标签复核')
    if route=='milkdrink'and '调制乳'in s:flags.append('含乳量代理未覆盖特定调制乳要求，不推断实际配料')
    if route=='powder'and re.search(r'婴|配方|初乳|羊奶|儿童|营养',s):flags.append('普通乳粉过程代理，不具备细分乳种与配方粉的代表性')
    if route=='frozen'and re.search(r'植物|豆冰|豆浆|植脂',s):flags.append('植物配料、乳脂及凝冻路线待核，保留乳基冷冻代理')
    if route in ('milk','pasteurized') and re.search(r'低脂|脱脂|零脂|高蛋白|skim|low.fat',s):flags.append('乳脂标准化和副产物流待核')
    sucrose_only=bool(re.search(r'(?:零|0|无|不加|未添加|不添加)\s*(?:添加)?\s*蔗糖|no (?:added )?sucrose|sucrose.free',s))
    if sucrose_only:flags.append('蔗糖限定只阻断精制蔗糖投入。未核糖浆、其他糖、代糖和天然乳糖，不推断无总糖。')
    if re.search(r'(?:0|零|无)\s*乳糖',s):flags.append('乳糖水解或膜分离未核，不能直接推为无外加糖')
    zero=sucrose_only or bool(re.search(r'0\s*(?:添加)?糖|零(?:添加)?糖|无糖|不含糖|不加糖|zero sugar|sugar.free|无蔗糖|无添加糖|\bdiet\b',s)
            or text(f.get('is_sugar_free'))in ('true','yes','1','是'))
    lean=bool(re.search(r'低糖|少糖|微糖|reduced sugar|low sugar',s))
    cold=route in COLD or bool(re.search(r'冷藏|低温|保鲜|refrigerat|chilled',s+' '+field(f,'storage')))
    if re.search(r'常温|ambient|shelf.stable',s+' '+field(f,'storage'))and route not in ('frozen','waterice'):cold=False
    percent=re.search(r'(\d{1,3}(?:\.\d+)?)\s*%\s*(?:复合|混合|水果|纯)?果[蔬]?汁',s)
    fruit_ratio=float(percent[1])*.01 if percent and route in JUICE else None
    if fruit_ratio is not None:require(0<fruit_ratio<=1,'果汁占比冲突')
    if fruit_ratio==1 and route=='fruittea':raise ContractError('产品含量与茶饮路线冲突')
    family='cold' if cold else 'shelf'
    # Equivalence categories are conservative. No comparison across mass and volume references.
    comparability='plain-water' if route in WATER and route!='sparkling_water' else route
    if route=='powder'and re.search(r'婴|初乳|羊奶',s):comparability+='-special'
    fat_grade=None
    if route in ('pasteurized','milk','powder'):
        if re.search(r'半脱脂|部分脱脂|低脂|semi.skim|partly.skim|low.fat',s):fat_grade='reduced'
        elif re.search(r'脱脂|零脂|0\s*脂|skim|fat.free',s):fat_grade='skim'
    if fat_grade:comparability+='/'+fat_grade
    if route=='grain'and re.search('浓浆|浓缩',s):comparability+='-paste'
    compare=comparability+'/'+family
    labels=dict(route=route,pack=pack,storage=family,industry=industry,scope='dated' if row['annual']else 'unverified')
    item=Item(row['id'],row['name'],'piece'if explicit else u,q,u,row['group'],compare,labels,row['sources'])
    strategy=dict(industry=industry,route=route,skim=bool(fat_grade),fat_grade=fat_grade,pack=pack,explicit=explicit,amount=q,unit=u,size_source=why,
          pack_source=pwhy,zero=zero,lean=lean,cold=cold,fruit_share=fruit_ratio,flags=flags,
          category=row['group'],method='按品类词和工艺线索匹配。特定营养标识只限制相应外加配料，未认定完整配方。')
    strategy.update(no_sucrose=sucrose_only)
    if route=='plant':
        soy=bool(re.search(r'大豆|豆奶|豆乳|soy.?milk',s));coco=bool(re.search(r'椰汁|椰乳|椰奶|coconut',s))
        strategy['botanical']='soy' if soy and not coco else 'coconut' if coco and not soy else 'mixed'
        flags.append('按名称选植物原料代理，乳化油脂、谷物与混合配比需标签核实')
    strategy['evidence_variants']={};strategy['rejected']=[]
    for entry in row.get('supplements',[]):
        val=entry['features'];c=val.get('container',pack)
        changes={}
        if 'net_mass'in val or 'net_volume'in val:
            unit='kg' if 'net_mass'in val else 'L'
            qty=val.get('net_mass',val.get('net_volume'))
            if explicit and (u!=unit or abs(q-qty)>1.e-8):
                strategy['rejected'].append(dict(source=entry['source'],reason='同名规格冲突，未合并'));continue
            if not explicit:
                changes.update(single=qty,single_unit=unit)
        if 'container'in val:changes.update(pack=c)
        if 'unconcentrated'in val:
            require(route in JUICE,'工艺属性与品类不符')
            if val['unconcentrated']:changes.update(route='pressed')
        if 'juice_share'in val:
            require(route in JUICE,'汁占比与类别不符')
            changes.update(fruit_share=val['juice_share'])
        if 'no_added_sugar'in val:
            if not val['no_added_sugar'] and zero:
                strategy['rejected'].append(dict(source=entry['source'],reason='外加糖线索与品名限定冲突，不能推出精糖用量'));continue
            changes.update(zero=val['no_added_sugar'])
        if 'chilled'in val:changes.update(cold=val['chilled'])
        if not changes:continue
        code=tag('alt',changes,entry['status'])
        z=strategy['evidence_variants'].setdefault(code,dict(changes=changes,status=entry['status'],sources=[]))
        if entry['source']not in z['sources']:z['sources'].append(entry['source'])
    if strategy['evidence_variants']:flags.append('存在补充证据条件，未覆盖原始目录假设')
    return item,strategy

