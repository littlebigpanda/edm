"""Optional AutoCAD COM DWG/DXF -> PDF candidate, retaining the selected layout's page setup."""
from pathlib import Path
import re
from cad_adapters.common import configuration,OwnedProcess,inputs,reference

def properties(document):
    import pythoncom,win32com.client
    summary=document.SummaryInfo
    result=[{'scope':'summary','name':name,'value':str(getattr(summary,name) or ''),'resolved':True}
        for name in ['Title','Subject','Author','Keywords','Comments','LastSavedBy','RevisionNumber','HyperlinkBase']]
    count=int(summary.NumCustomInfo())
    if count<0 or count+len(result)>256:raise ValueError('Native drawing property count exceeds 256')
    for index in range(count):
        key=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,'')
        value=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,'')
        summary.GetCustomByIndex(index,key,value)
        result.append({'scope':'custom','name':str(key.value),'value':str(value.value),'resolved':True})
    return result

def process(task,source,workdir):
    config=configuration('autocad')
    if source.suffix.lower() not in {'.dwg','.dxf'}:raise ValueError('AutoCAD adapter accepts DWG/DXF only')
    if task['operation'] not in {'EXPORT_PDF','EXTRACT_REFERENCES','EXTRACT_PROPERTIES'}:raise ValueError('This AutoCAD adapter does not export solid models to STEP')
    progid=config.get('progid','AutoCAD.Application')
    if not re.fullmatch(r'AutoCAD\.Application(?:\.[0-9]+(?:\.[0-9]+)?)?',progid):raise ValueError('Invalid AutoCAD ProgID')
    import pythoncom,win32com.client,win32process
    pythoncom.CoInitialize();owner=OwnedProcess('acad.exe');application=None;document=None
    try:
        application=win32com.client.DispatchEx(progid)
        _,pid=win32process.GetWindowThreadProcessId(int(application.HWND));owner.bind(pid)
        application.Visible=False
        root,files=inputs(task,workdir)
        document=application.Documents.Open(str(source),True)
        application.ActiveDocument=document
        references=[]
        for block in document.Blocks:
            if block.IsXRef:references.append(reference(block.Path,source,root,files))
        # External images/underlays need explicit assets and separate validation, not silent omission.
        forbidden={'AcDbRasterImage','AcDbPdfReference','AcDbDwfReference','AcDbDgnReference','AcDbOle2Frame','AcDbProxyEntity','AcDbProxyObject'}
        for block in document.Blocks:
            for entity in block:
                if str(entity.ObjectName) in forbidden:raise ValueError('External image/underlay/OLE/proxy content requires a verified companion PDF')
        software=('AutoCAD '+str(application.Version)+' / Ruite adapter 1')[:150]
        if task['operation']=='EXTRACT_PROPERTIES':
            values=properties(document)
            return {'result':'SUCCESS','software':software,'test_only':False,'properties':values,
                'evidence':'Read native drawing SummaryInfo and custom properties as text candidates, without changing codes, executing field values or saving the drawing.',
                'details':{'native_opened':True,'property_count':len(values),'configuration_basis':'document_metadata'}}
        if task['operation']=='EXTRACT_REFERENCES':
            return {'result':'SUCCESS','software':software,'test_only':False,'references':references,
                'evidence':'Opened the fixed native drawing read-only and read its XREF block paths; unresolved references are reported as candidates and are not remapped.'}
        if any(row['missing'] for row in references) or any(not row.get('attachment_id') for row in task['input_manifest']['entries']):raise ValueError('Drawing has references missing from the fixed package')
        layouts={str(layout.Name):layout for layout in document.Layouts}
        if task['configuration'] not in layouts:raise ValueError('Select an exact drawing layout, such as Model or Layout1; Default is not inferred')
        document.ActiveLayout=layouts[task['configuration']]
        if int(document.GetVariable('BACKGROUNDPLOT'))!=0:raise ValueError('Configure BACKGROUNDPLOT=0 in the dedicated node profile before use; the adapter does not change user settings')
        plotter=config.get('pdf_plotter','DWG To PDF.pc3')
        if not isinstance(plotter,str) or len(plotter)>150 or Path(plotter).name!=plotter or not plotter.lower().endswith('.pc3') or 'pdf' not in plotter.lower():raise ValueError('A local PDF PC3 configuration is required')
        output=Path(workdir)/'outputs'/'candidate.pdf';output.parent.mkdir(parents=True,exist_ok=True)
        if not document.Plot.PlotToFile(str(output),plotter):raise RuntimeError('Native PDF plot failed')
        if not output.is_file() or not output.stat().st_size:raise ValueError('Native PDF output is missing')
        return {'result':'SUCCESS','software':software,'test_only':False,'output_path':str(output),
            'evidence':'Read-only native drawing; exact selected layout and existing page setup; PDF PC3 file output only. No native save, LISP command or printer submission. Fonts, scale and linework require human verification.',
            'details':{'layout':task['configuration'],'layouts':list(layouts),'insunits':int(document.GetVariable('INSUNITS')),
                'plotter':plotter,'paper_units':int(document.ActiveLayout.PaperUnits),'native_opened':True}}
    finally:
        if application is not None and owner.owned:
            try:
                if document is not None:document.Close(False)
                application.Quit()
            except Exception:pass
        owner.close();document=None;application=None;pythoncom.CoUninitialize()
