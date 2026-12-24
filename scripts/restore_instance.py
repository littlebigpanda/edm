"""Generic preflight/new-target restore/verification. No demo users or passwords."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parent.parent
sys.path.insert(0,str(ROOT))
from scripts.recovery_verification import verify_backup,targets,verify_runtime_files,digest


def run(args,report=None):
    if report is None:report={}
    report.update({'schema':'rt.instance-recovery/1','at':datetime.now(timezone.utc).isoformat(),'mode':args.mode,'passed':False,'stage':'preflight',
            'database_created':False,'database_target_checked':False,'full_restore_performed':False,'login_or_business_acceptance_performed':False})
    source=Path(args.backup).resolve();runtime=targets(source,args.runtime,args.database,ROOT,existing=args.mode=='verify')
    report_path=Path(args.report).resolve() if args.report else None
    if report_path and (report_path.exists() or report_path==runtime or runtime in report_path.parents or report_path==source or source in report_path.parents):
        raise ValueError('报告须使用恢复集和恢复目标以外的新文件')
    manifest,checks=verify_backup(source,ROOT,allow_073=getattr(args,'compatible_073',False) and args.mode!='preflight');report['preflight']=checks
    prepared=None
    if getattr(args,'prepared',False):
        prepared=runtime.parent.parent/'recovery-cache'/checks['manifest_sha256']
        if args.mode!='restore' or runtime.parent.name!='isolated' or prepared.resolve()!=prepared:
            raise ValueError('隔离缓存不匹配')
        verify_runtime_files(manifest,prepared)
    if args.mode=='preflight':
        report['passed']=True;report['stage']='preflight_complete';return report,report_path
    marker=runtime/'restore-origin.json';identity={'database':args.database,'manifest_sha256':checks['manifest_sha256'],'database_restored':True}
    if args.mode=='restore':
        if os.environ.get('PGDATABASE')==args.database:raise ValueError('恢复目标不能是当前连接的数据库')
        import psycopg
        maintenance=os.environ.get('PGMAINTENANCEDB','postgres')
        with psycopg.connect(host=os.environ.get('PGHOST','127.0.0.1'),port=os.environ.get('PGPORT','55432'),
                user=os.environ.get('PGUSER','edm'),password=os.environ.get('PGPASSWORD',''),dbname=maintenance,connect_timeout=5) as connection:
            if connection.execute('SELECT 1 FROM pg_database WHERE datname=%s',[args.database]).fetchone():raise ValueError('目标数据库已存在，不会覆盖')
        report['database_target_checked']=True
        binary=Path(args.pg_bin).resolve();suffix='.exe' if os.name=='nt' else ''
        base=['-h',os.environ.get('PGHOST','127.0.0.1'),'-p',os.environ.get('PGPORT','55432'),'-U',os.environ.get('PGUSER','edm')]
        report['stage']='create_database'
        subprocess.run([str(binary/('createdb'+suffix)),*base,'--maintenance-db='+maintenance,args.database],check=True,capture_output=True,timeout=60)
        report['database_created']=True
        from scripts.recovery_files import copy_recovery_files
        report['stage']='copy_runtime'
        if prepared:
            import shutil
            runtime.mkdir(mode=0o777 if os.name=='nt' else 0o700)
            shutil.copytree(prepared/'vault',runtime/'vault',copy_function=os.link)
            shutil.copyfile(prepared/'secret.key',runtime/'secret.key')
        else:
            copy_recovery_files(source,runtime)
        marker.write_text(json.dumps({**identity,'database_restored':False},sort_keys=True),'utf-8')
        report['stage']='restore_database'
        from scripts.restore_watch import hours
        subprocess.run([str(binary/('pg_restore'+suffix)),*base,'-d',args.database,'--no-owner','--exit-on-error','--single-transaction',str(source/'database.dump')],check=True,capture_output=True,timeout=hours()*3600)
        report['full_restore_performed']=True
        if digest(source/'database.dump')!=manifest['files']['database.dump']['sha256']:raise ValueError('恢复期间数据库转储已变化，不能确认恢复完成')
        marker.write_text(json.dumps(identity,sort_keys=True),'utf-8')
    else:
        if not marker.is_file() or json.loads(marker.read_text('utf-8'))!=identity:raise ValueError('恢复来源标记与所选数据库/恢复点不一致')
    report['stage']='verify_runtime'
    verify_runtime_files(manifest,runtime)
    from scripts.recovery_files import verify_runtime_writes
    report['writable_vault_directories']=verify_runtime_writes(runtime)
    os.environ.update(PGDATABASE=args.database,EDM_RUNTIME=str(runtime),EDM_ERP_ENABLED='0',EDM_EXECUTION_REMINDERS_ENABLED='0',EDM_ISSUE_REMINDERS_ENABLED='0',EDM_DEMO_MODE='0',DJANGO_SETTINGS_MODULE='edm.settings')
    # Use the recovered key file even if the caller has a production override.
    os.environ.pop('EDM_SECRET_KEY',None)
    report['stage']='verify_database'
    import django
    django.setup()
    from scripts.recovery_inspection import inspect_restored
    report['verification']=inspect_restored(manifest)
    report['passed']=True;report['stage']='verification_complete'
    return report,report_path


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode',choices=['preflight','restore','verify'],default='preflight')
    parser.add_argument('--backup',required=True);parser.add_argument('--database',required=True);parser.add_argument('--runtime',required=True)
    parser.add_argument('--pg-bin',default=str(ROOT/'.tools/pgsql/bin'));parser.add_argument('--report')
    parser.add_argument('--compatible-073',action='store_true',help='Accept only the pinned 0.73.0 inventory during isolated restore and verify')
    parser.add_argument('--prepared',action='store_true',help='Use verified independent files from the isolated recovery cache')
    args=parser.parse_args();progress={}
    try:
        report,path=run(args,progress)
        if path:
            with path.open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
        print(json.dumps(report,ensure_ascii=False))
    except Exception as error:
        # No credentials, subprocess stderr, business values or traceback in output.
        print(json.dumps({**progress,'schema':'rt.instance-recovery/1','passed':False,'error_type':type(error).__name__,
            'error':str(error) if isinstance(error,(ValueError,FileExistsError)) else '恢复未完成；保留新库和新目录供核对，未删除任何已有库'},ensure_ascii=False),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':raise SystemExit(main())
