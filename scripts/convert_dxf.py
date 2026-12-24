"""Bounded local 2D DXF -> inert SVG. Never resolves files, images or XREFs."""
import json,os,sys,time
from pathlib import Path
work=Path(sys.argv[2]).resolve().parent
os.environ['XDG_CACHE_HOME']=str(work/'cache')
os.environ['XDG_CONFIG_HOME']=str(work/'config')
os.environ['MPLCONFIGDIR']=str(work/'matplotlib')
for variable in ['OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','MKL_NUM_THREADS']:os.environ[variable]='1'
if os.name!='nt':
    import resource
    resource.setrlimit(resource.RLIMIT_CPU,(55,60));resource.setrlimit(resource.RLIMIT_AS,(1536*1024**2,1536*1024**2))
import ezdxf
from ezdxf.addons.drawing import Frontend,RenderContext,svg,layout
from defusedxml import ElementTree

ALLOWED={'LINE','CIRCLE','ARC','LWPOLYLINE','POLYLINE','SPLINE','ELLIPSE','TEXT','MTEXT','INSERT','DIMENSION','SOLID','TRACE','HATCH','POINT','SEQEND','VERTEX','ATTDEF','ATTRIB'}

def convert(source,output,metadata,layout_name='Model'):
    started=time.monotonic();source=Path(source)
    if source.stat().st_size>20*1024*1024:raise ValueError('DXF 直接预览限 20 MB')
    document=ezdxf.readfile(source);auditor=document.audit()
    if auditor.has_errors:raise ValueError('DXF 结构存在错误，请查看经 CAD 核验的配套 PDF')
    for block in document.blocks:
        if block.block.is_xref or block.block.is_xref_overlay:raise ValueError('含外参块，当前不加载外部文件；请提供完整配套 PDF')
    count=0
    for style in document.styles:
        if any(character in style.dxf.font for character in ['/', '\\', ':']):raise ValueError('字体须使用本地已安装字体名称，不接受文件路径')
    for entity in document.entitydb.values():
        if not entity.is_alive:continue
        kind=entity.dxftype()
        if kind in {'IMAGE','PDFUNDERLAY','DWFUNDERLAY','DGNUNDERLAY','3DSOLID','BODY','REGION','MESH','3DFACE','SURFACE','OLE2FRAME'}:
            raise ValueError('含外部图像、底图或三维/ACIS 实体；当前仅支持独立二维 DXF')
        if kind in ALLOWED:
            count+=1
            if count>50000:raise ValueError('DXF 超过 50000 实体限额')
            for name in ['start','end','center','insert','location','elevation']:
                value=entity.dxf.get(name,None) if entity.dxf.is_supported(name) else None
                z=value.z if hasattr(value,'z') else value if name=='elevation' and isinstance(value,(int,float)) else 0
                if abs(z)>1e-9:raise ValueError('含非零 Z 坐标；当前不把三维 DXF 投影伪装成二维预览')
            if entity.dxf.is_supported('extrusion') and tuple(entity.dxf.get('extrusion',(0,0,1)))!=(0,0,1):raise ValueError('含非默认拉伸方向，需使用配套 PDF')
            if kind=='SPLINE' and any(abs(point[2])>1e-9 for point in [*entity.control_points,*entity.fit_points]):raise ValueError('含三维样条，需使用配套 PDF')
            if kind=='POLYLINE' and (entity.is_3d_polyline or entity.is_polygon_mesh or entity.is_poly_face_mesh):raise ValueError('含三维多段线或网格，需使用配套 PDF')
    if layout_name not in document.layouts:raise ValueError('DXF 布局不存在')
    target=document.layouts.get(layout_name)
    unknown={entity.dxftype() for entity in target if entity.dxftype() not in ALLOWED}
    if unknown:raise ValueError('暂不支持实体：'+','.join(sorted(unknown)))
    backend=svg.SVGBackend();Frontend(RenderContext(document),backend).draw_layout(target)
    content=backend.get_string(layout.Page(0,0)).encode('utf-8')
    if len(content)>30*1024*1024:raise ValueError('DXF 预览输出超过 30 MB')
    root=ElementTree.fromstring(content)
    for node in root.iter():
        if node.tag.split('}')[-1] not in {'svg','g','path','defs','style','rect','line','circle','ellipse','polyline','polygon','clipPath','text','tspan','title','desc','use'}:raise ValueError('不安全的 SVG 输出')
        if any(key.lower().startswith('on') or (key.split('}')[-1]=='href' and not value.startswith('#')) for key,value in node.attrib.items()):raise ValueError('SVG 包含外部引用')
    Path(output).write_bytes(content)
    info={'schema':'rt.dxf-preview/1','converter':'ezdxf-1.4.4-svg-v1','layout':layout_name,'layouts':list(document.layouts.names()),
        'insunits':int(document.header.get('$INSUNITS',0)),'entities':count,'seconds':round(time.monotonic()-started,3),
        'font_styles':[{'name':style.dxf.name,'font':style.dxf.font} for style in document.styles],
        'warnings':['二维浏览用途；字体/线型/布局须与源 CAD 核对','不支持 DWG、外参、外部图像、ACIS 或三维 DXF；失败请使用配套 PDF','SVG 自适应显示，不作为打印比例依据']}
    Path(metadata).write_text(json.dumps(info,ensure_ascii=False),encoding='utf-8')
    return info

if __name__=='__main__':convert(*sys.argv[1:])
