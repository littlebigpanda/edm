"""Read-only local inventory. No server requests, renaming, deletion or automatic publication."""
import argparse
import hashlib
import json
from pathlib import Path

def inventory(source):
    source=Path(source).resolve(strict=True)
    if not source.is_dir():raise ValueError('来源须为明确选择的目录')
    files=[];errors=[];hashes={};names={}
    for file in sorted(source.rglob('*')):
        if file.is_symlink() or not file.resolve().is_relative_to(source):
            errors.append({'path':str(file),'error':'不读取符号链接或外部引用'});continue
        if not file.is_file():continue
        before=file.stat();digest=hashlib.sha256()
        try:
            with file.open('rb') as stream:
                for block in iter(lambda:stream.read(8*1024*1024),b''):digest.update(block)
            after=file.stat()
            if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):raise ValueError('盘点期间文件发生修改')
            row={'path':source.name+'/'+file.relative_to(source).as_posix(),'size':after.st_size,'sha256':digest.hexdigest(),
                'modified_ns':after.st_mtime_ns,'extension':file.suffix.lower()}
            files.append(row);hashes.setdefault(row['sha256'],[]).append(row['path']);names.setdefault(file.name.casefold(),set()).add(row['sha256'])
        except (OSError,ValueError) as error:errors.append({'path':str(file),'error':str(error)})
    return {'schema':'rt.readonly-inventory/1','source':str(source),'files':files,'errors':errors,'count':len(files),
        'bytes':sum(row['size'] for row in files),'same_content':[{'sha256':sha,'paths':paths} for sha,paths in hashes.items() if len(paths)>1],
        'same_name_different_content':[name for name,values in names.items() if len(values)>1],
        'note':'只读盘点；相同内容不合并业务资料。后续明确映射主档、配套角色和核验说明。'}

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--source',required=True);parser.add_argument('--output',required=True)
    args=parser.parse_args();source=Path(args.source).resolve(strict=True);output=Path(args.output).resolve()
    if output.is_relative_to(source):raise SystemExit('盘点结果须写入来源目录之外')
    if output.exists():raise SystemExit('结果文件已存在，请使用新的输出路径')
    result=inventory(source);output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:json.dump(result,stream,ensure_ascii=False,indent=2)
    print(json.dumps({'count':result['count'],'bytes':result['bytes'],'errors':len(result['errors']),'output':str(output)},ensure_ascii=False))
if __name__=='__main__':main()
