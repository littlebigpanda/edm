"""Small synthetic recovery inputs; never restores a PostgreSQL database."""
import argparse
import hashlib
import json
import os
import subprocess
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest.mock import patch,MagicMock
from scripts import recovery_verification as checks,restore_instance
from scripts.recovery_files import copy_recovery_files,verify_runtime_writes


class RecoveryVerificationTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(__file__).resolve().parent.parent/'runtime/recovery-preflight-tests'/uuid.uuid4().hex
        self.app=self.folder/'app';self.source=self.folder/'backup';self.runtime=self.folder/'restored'
        self.source.mkdir(parents=True);self.app.mkdir()
        for name in [*checks.ROOT_FILES,'edm/settings.py','web/src/App.vue','web/dist/app.js']:
            path=self.app/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text('synthetic '+name,'utf-8')
        with zipfile.ZipFile(self.source/'application.zip','w') as archive:
            for name in checks.application_files(self.app):archive.write(self.app/name,name)
        for name in checks.REQUIRED-{'application.zip'}:(self.source/name).write_bytes(b'synthetic recovery bytes')
        file=self.source/'vault/aa/fixed';file.parent.mkdir(parents=True);file.write_bytes(b'synthetic CAD bytes')
        self.manifest={'schema':'rt.backup/1','files':{},'row_counts':{'auth_user':0,'core_blob':1,'django_migrations':0}}
        for path in self.source.rglob('*'):
            if path.is_file():self.manifest['files'][path.relative_to(self.source).as_posix()]={'sha256':checks.digest(path),'size':path.stat().st_size}
        self.save_manifest()

    def save_manifest(self):(self.source/'manifest.json').write_text(json.dumps(self.manifest),'utf-8')
    def verify(self):return checks.verify_backup(self.source,self.app)
    def args(self,mode='preflight'):return argparse.Namespace(mode=mode,backup=str(self.source),database='edm_restore_synthetic',runtime=str(self.runtime),pg_bin=str(self.folder/'pg'),report=None)

    def test_preflight_checks_every_file_and_application_without_database_or_target_writes(self):
        with patch.object(restore_instance,'ROOT',self.app),patch.object(subprocess,'run') as execute:
            result,_=restore_instance.run(self.args())
        self.assertTrue(result['passed']);self.assertTrue(result['preflight']['application_matches']);self.assertFalse(result['full_restore_performed'])
        self.assertFalse(self.runtime.exists());execute.assert_not_called()

    def test_corrupt_missing_or_unlisted_vault_file_is_rejected(self):
        file=self.source/'vault/aa/fixed';file.write_bytes(b'changed')
        with self.assertRaises(ValueError):self.verify()
        file.unlink()
        with self.assertRaises(ValueError):self.verify()
        file.write_bytes(b'synthetic CAD bytes');(self.source/'vault/aa/extra').write_bytes(b'extra')
        with self.assertRaises(ValueError):self.verify()

    def test_path_escape_absolute_windows_and_duplicate_separators_are_rejected(self):
        for name in ['../outside','/root','C:/secret','vault\\secret','a//b','a/./b','a/../b']:
            with self.subTest(name=name),self.assertRaises(ValueError):checks.relative_name(name)

    def test_required_files_and_table_inventory_cannot_be_omitted(self):
        del self.manifest['files']['secret.key'];self.save_manifest()
        with self.assertRaises(ValueError):self.verify()
        self.manifest['files']['secret.key']={'sha256':checks.digest(self.source/'secret.key'),'size':(self.source/'secret.key').stat().st_size}
        del self.manifest['row_counts']['auth_user'];self.save_manifest()
        with self.assertRaises(ValueError):self.verify()

    def test_invalid_counts_are_rejected(self):
        for table,value in [('auth_user',True),('auth_user',-1),('auth_user;DROP TABLE core_blob',0)]:
            self.manifest['row_counts'][table]=value;self.save_manifest()
            with self.subTest(table=table,value=value),self.assertRaises(ValueError):self.verify()

    def test_different_application_or_extra_source_cannot_restore_same_schema_backup(self):
        path=self.app/'edm/settings.py';original=path.read_bytes();path.write_bytes(b'newer source')
        with self.assertRaises(ValueError):self.verify()
        path.write_bytes(original);(self.app/'edm/extra.py').write_bytes(b'unmatched code')
        with self.assertRaises(ValueError):self.verify()

    def test_archive_duplicate_entry_is_rejected_even_when_checksums_match(self):
        with zipfile.ZipFile(self.source/'application.zip','a') as archive:archive.writestr('edm/settings.py',b'duplicate')
        path=self.source/'application.zip';self.manifest['files']['application.zip']={'size':path.stat().st_size,'sha256':checks.digest(path)};self.save_manifest()
        with self.assertRaises(ValueError):self.verify()

    def test_existing_primary_and_source_overlapping_runtime_targets_are_rejected(self):
        for target in [self.source,self.source/'nested',self.app,self.app/'runtime',self.app/'runtime/vault/aa',self.app/'edm/restore']:
            with self.subTest(target=str(target)),self.assertRaises(ValueError):checks.targets(self.source,target,'edm_restore_synthetic',self.app)
        self.runtime.mkdir()
        with self.assertRaises(ValueError):checks.targets(self.source,self.runtime,'edm_restore_synthetic',self.app)

    def test_production_database_and_invalid_names_are_rejected(self):
        for name in ['edm','edm_windows_m4','postgres','edm_restore_UPPER','edm_restore_','edm_restore_x;drop','edm_restore_'+'a'*49]:
            with self.subTest(name=name),self.assertRaises(ValueError):checks.targets(self.source,self.runtime,name,self.app)

    def test_empty_formal_instance_can_copy_key_and_make_empty_writable_vault(self):
        (self.source/'vault/aa/fixed').unlink();(self.source/'vault/aa').rmdir();(self.source/'vault').rmdir()
        del self.manifest['files']['vault/aa/fixed'];self.manifest['row_counts']['core_blob']=0;self.save_manifest()
        self.verify();copy_recovery_files(self.source,self.runtime)
        self.assertEqual(verify_runtime_writes(self.runtime),1);checks.verify_runtime_files(self.manifest,self.runtime)

    def test_runtime_file_corruption_or_unlisted_files_are_rejected(self):
        copy_recovery_files(self.source,self.runtime);checks.verify_runtime_files(self.manifest,self.runtime)
        (self.runtime/'vault/aa/fixed').write_bytes(b'changed')
        with self.assertRaises(ValueError):checks.verify_runtime_files(self.manifest,self.runtime)
        (self.runtime/'vault/aa/fixed').write_bytes(b'synthetic CAD bytes');(self.runtime/'vault/aa/extra').write_bytes(b'extra')
        with self.assertRaises(ValueError):checks.verify_runtime_files(self.manifest,self.runtime)

    def test_verify_requires_matching_origin_marker_before_django_or_database(self):
        copy_recovery_files(self.source,self.runtime)
        with patch.object(restore_instance,'ROOT',self.app),self.assertRaises(ValueError):restore_instance.run(self.args('verify'))
        (self.runtime/'restore-origin.json').write_text(json.dumps({'database':'other','manifest_sha256':'wrong'}),'utf-8')
        with patch.object(restore_instance,'ROOT',self.app),self.assertRaises(ValueError):restore_instance.run(self.args('verify'))

    def test_existing_database_refuses_restore_before_copy_or_create(self):
        with patch.object(restore_instance,'ROOT',self.app),patch('psycopg.connect') as connect,patch.object(subprocess,'run') as execute:
            connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=(1,)
            with self.assertRaises(ValueError):restore_instance.run(self.args('restore'))
        execute.assert_not_called();self.assertFalse(self.runtime.exists())

    def test_partial_pg_restore_failure_preserves_new_files_and_reports_actual_stage(self):
        progress={}
        with patch.object(restore_instance,'ROOT',self.app),patch('psycopg.connect') as connect,patch.object(subprocess,'run') as execute:
            connect.return_value.__enter__.return_value.execute.return_value.fetchone.return_value=None
            execute.side_effect=[MagicMock(returncode=0),subprocess.CalledProcessError(1,['pg_restore'],stderr=b'PRIVATE_CONTENT')]
            with self.assertRaises(subprocess.CalledProcessError):restore_instance.run(self.args('restore'),progress)
        self.assertTrue(progress['database_created']);self.assertFalse(progress['full_restore_performed']);self.assertEqual(progress['stage'],'restore_database')
        self.assertTrue((self.runtime/'restore-origin.json').exists());self.assertFalse(json.loads((self.runtime/'restore-origin.json').read_text('utf-8'))['database_restored']);self.assertTrue((self.source/'manifest.json').exists())
        self.assertNotIn('PRIVATE_CONTENT',json.dumps(progress))

    def test_generic_verify_disables_integrations_and_never_authenticates_demo_accounts(self):
        copy_recovery_files(self.source,self.runtime)
        (self.runtime/'restore-origin.json').write_text(json.dumps({'database':'edm_restore_synthetic','manifest_sha256':checks.digest(self.source/'manifest.json'),'database_restored':True}),'utf-8')
        with patch.object(restore_instance,'ROOT',self.app),patch('django.setup'),patch('scripts.recovery_inspection.inspect_restored',return_value={'schema_matches':True,'database_writes':False}) as inspect,patch.dict(os.environ,{'EDM_ERP_ENABLED':'1','EDM_EXECUTION_REMINDERS_ENABLED':'1','EDM_ISSUE_REMINDERS_ENABLED':'1','EDM_DEMO_MODE':'1','EDM_SECRET_KEY':'SENSITIVE_KEY'}):
            result,_=restore_instance.run(self.args('verify'))
            self.assertEqual(os.environ['EDM_ERP_ENABLED'],'0');self.assertEqual(os.environ['EDM_EXECUTION_REMINDERS_ENABLED'],'0');self.assertNotIn('EDM_SECRET_KEY',os.environ)
            self.assertEqual(os.environ['EDM_ISSUE_REMINDERS_ENABLED'],'0')
        inspect.assert_called_once();self.assertTrue(result['passed']);self.assertFalse(result['login_or_business_acceptance_performed'])

    def test_report_cannot_overwrite_existing_file_or_pollute_target(self):
        report=self.folder/'report.json';report.write_text('keep','utf-8')
        for path in [report,self.runtime/'report.json',self.source/'report.json']:
            args=self.args();args.report=str(path)
            with patch.object(restore_instance,'ROOT',self.app),self.assertRaises(ValueError):restore_instance.run(args)
        self.assertEqual(report.read_text('utf-8'),'keep');self.assertFalse(self.runtime.exists())


if __name__=='__main__':unittest.main()
