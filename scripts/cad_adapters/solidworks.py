"""Optional SOLIDWORKS COM implementation. Source only; requires licensed Windows validation."""
from pathlib import Path
import re
from cad_adapters.common import configuration,OwnedProcess,inputs,reference

def properties(document,configuration_name,document_type):
    import pythoncom,win32com.client
    result=[]
    managers=[('document','')]+([('configuration',configuration_name)] if document_type!=3 else [])
    for scope,name in managers:
        manager=document.Extension.CustomPropertyManager(name)
        names=manager.GetNames() or []
        if len(result)+len(names)>256:raise ValueError('Native custom property count exceeds 256')
        for key in names:
            raw=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,'')
            resolved=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BSTR,'')
            was_resolved=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BOOL,False)
            linked=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_BOOL,False)
            status=manager.Get6(str(key),False,raw,resolved,was_resolved,linked)
            if int(status)==0:raise ValueError('Native custom property disappeared while reading')
            result.append({'scope':scope,'name':str(key),'raw_value':str(raw.value),
                'value':str(resolved.value) if was_resolved.value else str(raw.value),'resolved':bool(was_resolved.value)})
    return result

def process(task,source,workdir):
    config=configuration('solidworks')
    if source.suffix.lower() not in {'.sldprt','.sldasm','.slddrw'}:raise ValueError('SolidWorks adapter accepts native part/assembly/drawing only')
    progid=config.get('progid','SldWorks.Application')
    if not re.fullmatch(r'SldWorks\.Application(?:\.[0-9]+)?',progid):raise ValueError('Invalid SOLIDWORKS ProgID')
    import pythoncom,win32com.client
    pythoncom.CoInitialize();owner=OwnedProcess('SLDWORKS.exe');application=None;document=None
    try:
        application=win32com.client.DispatchEx(progid)
        owner.bind(application.GetProcessID())
        application.Visible=False
        root,files=inputs(task,workdir);references=[];unresolved=False
        # Inspect only declared files, one at a time. Disable traversal/search into unrelated directories.
        for row,file in files.values():
            if file.suffix.lower() not in {'.sldprt','.sldasm','.slddrw'}:continue
            values=application.GetDocumentDependencies2(str(file),False,False,False) or []
            if len(values)%2:raise ValueError('SOLIDWORKS returned an unexpected dependency array')
            for index in range(0,len(values),2):
                entry=reference(values[index+1],file,root,files)
                unresolved=unresolved or entry['missing'];references.append(entry)
        version=str(application.RevisionNumber())
        software=('SOLIDWORKS API '+version+' / Ruite adapter 1')[:150]
        if task['operation']=='EXTRACT_REFERENCES':
            unique={(row['path'],row['configuration'],row['reference_type'],row['parent_path']):row for row in references}
            return {'result':'SUCCESS','software':software,'test_only':False,'references':list(unique.values()),
                'evidence':'Read native as-saved dependency metadata in the fixed package. Child configurations are declared, not inferred; unresolved references require manual mapping.',
                'details':{'native_opened':False,'dependency_basis':'as_saved_metadata','configuration_basis':'declared_package','unresolved':unresolved}}
        if unresolved or any(not row.get('attachment_id') for row in task['input_manifest']['entries']):raise ValueError('Fixed package contains unresolved/virtual/suppressed references; resolve them in native CAD first')
        document_type={'.sldprt':1,'.sldasm':2,'.slddrw':3}[source.suffix.lower()]
        errors=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_I4,0)
        warnings=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_I4,0)
        # swOpenDocOptions_Silent | swOpenDocOptions_ReadOnly; no macros or rebuild commands are invoked.
        document=application.OpenDoc6(str(source),document_type,3,task['configuration'] if document_type!=3 else '',errors,warnings)
        if document is None or errors.value or warnings.value:raise RuntimeError('Native open returned errors/warnings: '+str(errors.value)+' / '+str(warnings.value))
        if document_type!=3 and not document.ShowConfiguration2(task['configuration']):raise ValueError('Requested CAD configuration does not exist')
        current=application.GetFirstDocument()
        loaded=0
        while current is not None:
            loaded+=1
            if loaded>2000:raise ValueError('Native loaded-document collection exceeds limit')
            name=str(current.GetPathName())
            if not name or str(Path(name).resolve()).casefold() not in files:raise ValueError('Native CAD loaded a document outside the fixed input package')
            current=current.GetNext()
        if task['operation']=='EXTRACT_PROPERTIES':
            values=properties(document,task['configuration'],document_type)
            return {'result':'SUCCESS','software':software,'test_only':False,'properties':values,
                'evidence':'Read document and exact selected-configuration custom properties in native CAD, keeping raw expressions and resolved values as candidates. No master code or original was modified.',
                'details':{'native_opened':True,'configuration':task['configuration'],'property_count':len(values)}}
        if task['operation']=='EXPORT_STEP':
            if document_type==3:raise ValueError('A drawing cannot be exported as model STEP')
            suffix='.step';export_data=None
        elif task['operation']=='EXPORT_PDF':
            if document_type!=3:raise ValueError('2D PDF export requires the corresponding native SLDDRW; part/assembly 3D PDF is not substituted')
            if task['configuration']!='Default':raise ValueError('This drawing adapter exports all sheets with configuration Default')
            suffix='.pdf';export_data=application.GetExportFileData(1)
            export_data.ViewPdfAfterSaving=False
        else:raise ValueError('Unsupported SolidWorks operation')
        output=Path(workdir)/'outputs'/('candidate'+suffix);output.parent.mkdir(parents=True,exist_ok=True)
        errors=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_I4,0)
        warnings=win32com.client.VARIANT(pythoncom.VT_BYREF|pythoncom.VT_I4,0)
        if not document.Extension.SaveAs3(str(output),0,1,export_data,None,errors,warnings) or errors.value or warnings.value:
            raise RuntimeError('Native export returned errors/warnings: '+str(errors.value)+' / '+str(warnings.value))
        if not output.is_file() or not output.stat().st_size:raise ValueError('Native export did not create output')
        return {'result':'SUCCESS','software':software,'test_only':False,'output_path':str(output),
            'evidence':'Opened the exact fixed package read-only; checked loaded native document paths and configuration; exported without saving native originals. Human geometry/unit/layout verification remains required.',
            'details':{'native_opened':True,'configuration':task['configuration'],'loaded_documents':loaded,'source_format':source.suffix.lower(),'native_warnings':0}}
    finally:
        if application is not None and owner.owned:
            try:application.CloseAllDocuments(True);application.ExitApp()
            except Exception:pass
        owner.close();document=None;application=None;pythoncom.CoUninitialize()
