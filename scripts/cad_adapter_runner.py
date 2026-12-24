"""Run one explicitly chosen local adapter in a separate process, never from uploaded bytes."""
import importlib.util
import json
from pathlib import Path
import sys

def main():
    task_file,adapter_file,result_file=sys.argv[1:]
    envelope=json.loads(Path(task_file).read_text(encoding='utf-8'))
    try:
        spec=importlib.util.spec_from_file_location('edm_trusted_cad_adapter',Path(adapter_file).resolve(strict=True))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        result=module.process(envelope['task'],Path(envelope['source']),Path(envelope['work']))
        if not isinstance(result,dict):raise ValueError('Adapter must return a metadata object')
    except Exception as error:
        result={'result':'FAILED','software':'EDM isolated CAD adapter runner','test_only':True,
            'evidence':(type(error).__name__+': '+str(error))[:1000]}
    Path(result_file).write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')

if __name__=='__main__':main()
