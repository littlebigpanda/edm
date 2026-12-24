"""Stable field names and processing limits. Safe to import outside the extractor."""
VERSION='local-title-7'
SUPPORTED=('.pdf','.dwg','.dxf','.jpg','.jpeg','.png','.tif','.tiff','.webp')

FIELDS={
    'code':('图号',100,('图号','图纸编号','图纸号','图纸代号','图样代号','图样编号','零件图号','图纸编码','代号','DRAWING NUMBER','DRAWING NO','DWG NO','DWG NUMBER','DRG NO','DWGNO','DWG#','DRAWING#','PART NUMBER','PART NO','PARTNO','DOC NO','图番')),
    'title':('名称',200,('图纸名称','图样名称','零件名称','零件名','图名','产品名称','部件名称','名称','品名','图纸标题','DRAWING TITLE','DRAWING NAME','DWG TITLE','DESC','TITLE','PART NAME','PARTNAME','DESCRIPTION','NAME')),
    'revision':('版本',40,('版本号','修订号','版本','版次','修订版次','版别','版号','修订','版序','REVISION NO','REVISION','REV INDEX','REV NO','REV','VERSION','VER')),
    'material':('材料',80,('材料牌号','材料名称','材料规格','材质','材料','原材料','MATL','MATERIAL','MAT','材质牌号')),
    'scale':('比例',32,('比例尺','绘图比例','比例','SCALE')),
    'format':('图幅',24,('图纸幅面','图纸大小','幅面','图幅','PAPER SIZE','SHEET SIZE','FORMAT','SIZE')),
    'surface_finish':('表面处理',80,('表面处理','表面要求','表处','SURFACE FINISH','SURFACE TREATMENT','FINISH','COATING')),
    'sheet':('张次',40,('页次','页码','张次','张号','SHEET NO','SHEET','PAGE NO','PAGE')),
    'weight':('重量',32,('重量','净重','质量','WEIGHT','MASS')),
    'reference_standard':('引用标准',120,('执行标准','引用标准','标准号','STANDARD','STD NO')),
    'designer':('设计',64,('设计者','设计人','设计','制图','绘图','制图人','DRAWN BY','DRAWN','DESIGNER','DESIGNED BY')),
    'date':('日期',40,('制图日期','设计日期','日期','DRAWING DATE','DATE')),
}
CORE=('code','title','revision','material')
MAPPABLE=('title','material','surface_finish','reference_standard')

DEFAULT_CONFIG={'method':'auto','rotation':0,'auto_rotate':True}
FAILURES={
    'invalid':'无法解析原件，请核对格式或重新导出。',
    'access':'申请人的编辑或预览权限已变更，请由有权的人员重新发起。',
    'stale':'草稿已换版或冻结，请回到图纸核对当前版本。',
    'source':'原件或读图依据校验不通过，请联系管理员检查文件库。',
    'limit':'文件、页数或图面复杂度超过识别上限，请使用更小的独立图面。',
    'page':'原件中没有这一页，请重新选择页码。',
    'layout':'本页宽高比与模板相差超过 5%，请核对方向或改为自动定位。',
    'paper':'PDF 实际图幅与企业模板不同，请核实图幅或换用其他模板。',
    'ocr_disabled':'当前文件或实例无法执行强制 OCR，请选择自动读图或图内文字。',
    'set_limit':'成套页数超过上限，请移出文件后重试，或拆为多个批次。',
    'timeout':'本次处理超时，原件保留。可缩小选区或改用图内文字。',
    'unsupported':'暂不支持该图面。请提供独立二维 DWG、DXF、PDF 或扫描图。',
    'dwg_engine':'本机 DWG 读图组件不可用，请联系管理员核对安装。',
    'dwg_version':'DWG 文件头或版本不受支持。请使用 R14 至 2018 格式的独立二维原件或配套 PDF。',
    'dwg_invalid':'未能完整解析 DWG，请检查文件、密码保护或代理对象。可改用独立二维副本核对。',
    'dwg_dependency':'DWG 有外部参照、三维实体或嵌入对象，无法独立读图。请从 CAD 导出完整的单独图面。',
    'engine':'本地读图工具暂不可用，请联系管理员检查。',
    'renderer':'本地 PDF 渲染组件暂不可用，请联系管理员检查。',
    'encrypted':'PDF 已加密，请提供经授权的未加密副本。',
    'io':'暂时无法读写图面，请检查存储空间。',
    'interrupted':'上次识别已中断，请重试。',
}


def number(value, low, high, label):
    if isinstance(value,str) and value.isascii() and value.isdigit() and len(value)<=8:
        value=int(value)
    if type(value)!=int or not low<=value<=high:
        raise ValueError(f'{label}须在 {low} 至 {high} 之间')
    return value


def rectangle(value):
    if (not isinstance(value,list) or len(value)!=4 or
            any(type(n)!=int or n<0 or n>10000 for n in value)
            or value[2]-value[0]<20 or value[3]-value[1]<20):
        raise ValueError('选区过小或超出图面，请重新框选')
    return value


def configuration(data,*,layout=False):
    if not isinstance(data,dict) or set(data)-{'method','rotation','area','aspect','zones','auto_rotate'}:
        raise ValueError('图面识别参数无效')
    method,rotation=data.get('method','auto'),data.get('rotation',0)
    if method not in ('auto','text','ocr') or type(rotation)!=int or rotation not in (0,90,180,270):
        raise ValueError('请核对读图方式和方向')
    cfg={'method':method,'rotation':rotation}
    if data.get('area') is not None:
        cfg['area']=rectangle(data['area'])
    zones=data.get('zones',{})
    if not isinstance(zones,dict) or set(zones)-set(FIELDS):
        raise ValueError('不支持的定位字段')
    if zones:
        cfg['zones']={k:rectangle(box) for k,box in zones.items()}
    if layout and not (cfg.get('area') or zones):
        raise ValueError('请先框选标题栏或指定字段位置')
    if layout or data.get('aspect') is not None:
        value=data.get('aspect')
        if type(value) not in (int,float) or not .01<=value<=100:
            raise ValueError('请从当前图面获取模板宽高比')
        cfg['aspect']=round(value,6)
    automatic=data.get('auto_rotate',True)
    if type(automatic)!=bool:raise ValueError('自动定向设置无效')
    cfg['auto_rotate']=automatic and not (rotation or layout or cfg.get('area') or zones or method!='auto')
    return cfg
