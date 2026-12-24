"""One input -> self contained GLB + XDE tree. No database credentials required."""
import json
import os
import sys
import time
from pathlib import Path

def limit_resources():
    if os.name == 'nt':
        return
    import resource
    resource.setrlimit(resource.RLIMIT_AS, (2*1024**3, 2*1024**3))
    cap=max(5,min(300,int(os.environ.get('EDM_STEP_CPU_SECONDS','240'))))
    resource.setrlimit(resource.RLIMIT_CPU, (cap,cap))

def convert(source, output, metadata):
    from OCP.TDocStd import TDocStd_Document
    from OCP.TCollection import TCollection_ExtendedString, TCollection_AsciiString
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.collections import Sequence_TDF_Label as TDF_LabelSequence
    from OCP.TDataStd import TDataStd_Name
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.RWGltf import RWGltf_CafWriter
    from OCP.collections import IndexedDataMap_TCollection_AsciiString_TCollection_AsciiString as TColStd_IndexedDataMapOfStringString
    from OCP.Message import Message_ProgressRange
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt
    start = time.monotonic()
    doc = TDocStd_Document(TCollection_ExtendedString('RT-EDM'))
    reader = STEPCAFControl_Reader()
    reader.SetNameMode(True); reader.SetColorMode(True); reader.SetLayerMode(True)
    if reader.ReadFile(str(source)) != IFSelect_RetDone or not reader.Transfer(doc):
        raise ValueError('STEP 解析失败，未生成预览')
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    roots = TDF_LabelSequence(); shapes.GetFreeShapes(roots)
    if roots.Length() == 0: raise ValueError('STEP 没有可显示的实体')
    def label_name(label):
        attr = TDataStd_Name()
        return attr.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), attr) else '未命名部件'
    nodes = 0
    def tree(label, depth=0):
        nonlocal nodes
        nodes += 1
        if depth > 24 or nodes > 1000: raise ValueError('模型超过本轮 1000 节点或 24 层上限')
        from OCP.TDF import TDF_Label
        referred = TDF_Label()
        target = label
        if shapes.IsReference_s(label) and shapes.GetReferredShape_s(label, referred): target = referred
        children = TDF_LabelSequence()
        shapes.GetComponents_s(target, children, False)
        name=label_name(label)
        if name.startswith('=>['): name=label_name(target)
        return {'name': name, 'children':[tree(children.Value(i),depth+1) for i in range(1,children.Length()+1)]}
    hierarchy = [tree(roots.Value(i)) for i in range(1, roots.Length()+1)]
    box = Bnd_Box()
    for i in range(1, roots.Length()+1):
        shape = shapes.GetShape_s(roots.Value(i))
        mesh = BRepMesh_IncrementalMesh(shape, 0.1, False, 0.35, False)
        if not mesh.IsDone(): raise ValueError('模型网格生成失败')
        BRepBndLib.Add_s(shape, box)
    writer = RWGltf_CafWriter(TCollection_AsciiString(str(output)), True)
    writer.SetMergeFaces(True)
    # OCCT geometry is mm, Z-up; glTF is meters, Y-up.
    writer.ChangeCoordinateSystemConverter().SetInputLengthUnit(0.001)
    writer.ChangeCoordinateSystemConverter().SetInputCoordinateSystem(gp_Ax3(gp_Pnt(0,0,0), gp_Dir(0,0,1), gp_Dir(1,0,0)))
    if not writer.Perform(doc,TColStd_IndexedDataMapOfStringString(),Message_ProgressRange()):
        raise ValueError('GLB 写出失败')
    result = {'roots':hierarchy, 'nodes':nodes, 'source_unit':'normalized_mm', 'glb_unit':'meter',
              'bounds_mm':[*box.CornerMin().Coord(),*box.CornerMax().Coord()], 'seconds':round(time.monotonic()-start,3), 'linear_deflection_mm':0.1,
              'coordinate_system':'STEP Z-up -> glTF Y-up'}
    Path(metadata).write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')
    return result

if __name__ == '__main__':
    limit_resources()
    try: convert(*sys.argv[1:4])
    except Exception as exc:
        print(f'{type(exc).__name__}: {exc}',file=sys.stderr); sys.exit(1)
