"""Regression for restoring a read-only backup as an unprivileged Linux user."""
from pathlib import Path
import os
import tempfile
import unittest
import uuid
import shutil
from contextlib import contextmanager
from scripts.recovery_files import copy_recovery_files, verify_runtime_writes

@contextmanager
def test_directory():
    base=(Path(__file__).resolve().parent.parent/'runtime/recovery-files-tests') if os.name=='nt' else Path(tempfile.gettempdir())/'edm-recovery-files-tests'
    base.mkdir(parents=True,exist_ok=True)
    folder=base/uuid.uuid4().hex
    folder.mkdir()
    try:yield folder
    finally:
        if not folder.resolve().is_relative_to(base.resolve()):raise ValueError('Invalid test cleanup path')
        shutil.rmtree(folder)

class RecoveryFilesTests(unittest.TestCase):
    def test_new_runtime_is_writable_and_backup_bytes_and_modes_remain_fixed(self):
        with test_directory() as folder:
            source=Path(folder)/'backup'
            bucket=source/'vault'/'aa';bucket.mkdir(parents=True)
            original=bucket/'original';original.write_bytes(b'fixed synthetic CAD bytes')
            (source/'secret.key').write_bytes(b'synthetic key')
            if os.name!='nt':
                original.chmod(0o400);bucket.chmod(0o500);(source/'vault').chmod(0o500)
            try:
                target=Path(folder)/'new-runtime'
                copy_recovery_files(source,target)
                self.assertEqual(verify_runtime_writes(target),2)
                self.assertEqual((target/'vault/aa/original').read_bytes(),original.read_bytes())
                if os.name!='nt':
                    self.assertEqual(original.stat().st_mode & 0o777,0o400)
                    self.assertEqual(bucket.stat().st_mode & 0o777,0o500)
                    self.assertEqual((target/'vault/aa').stat().st_mode & 0o777,0o700)
                    self.assertEqual((target/'secret.key').stat().st_mode & 0o777,0o600)
                self.assertFalse(list((target/'vault').rglob('.restore-probe-*')))
                self.assertEqual(list((target/'tmp').iterdir()),[])
            finally:
                bucket.chmod(0o700);(source/'vault').chmod(0o700);original.chmod(0o600)

    def test_existing_runtime_is_never_overwritten(self):
        with test_directory() as folder:
            target=Path(folder)/'existing';target.mkdir();marker=target/'keep';marker.write_bytes(b'keep')
            with self.assertRaises(FileExistsError):copy_recovery_files(Path(folder)/'missing-source',target)
            self.assertEqual(marker.read_bytes(),b'keep')
