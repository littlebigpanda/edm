"""Synthetic local files only, no database."""
import hashlib
import json
import os
import shutil
from pathlib import Path
from unittest import TestCase, mock
from uuid import uuid4
os.environ.setdefault('DJANGO_SETTINGS_MODULE','edm.settings')
import django
django.setup()
from django.test import override_settings
from edm.core import backup_center as b
from edm.core.backup_dedup import BackupFiles,mode


class IncrementalTests(TestCase):
    def setUp(self):
        root=Path('runtime/incremental-tests').resolve()/uuid4().hex
        root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree,root)
        self.root=root
        self.live=root/'live'
        self.live.write_bytes(b'unchanged')
        self.sha=hashlib.sha256(self.live.read_bytes()).hexdigest()
        self.size=self.live.stat().st_size
        self.rel='vault/ab/ab123456-0123-0123-0123-0123456789ab'
        self.first=root/'first'/self.rel
        self.first.parent.mkdir(parents=True)
        BackupFiles().put(self.live,self.first,self.sha,self.size)
        self.manifest=root/'first'/'manifest.json'
        self.manifest.write_text(json.dumps({'backup_mode':'incremental','files':{
            self.rel:{'sha256':self.sha,'size':self.size}}}))
        self.expected=b.digest(self.manifest)
        self.writer=BackupFiles()
        self.writer.index(self.manifest.parent,self.expected)

    def test_detached_from_live_and_survives_pruning(self):
        self.assertFalse(self.live.samefile(self.first))
        second=self.root/'second'
        self.writer.put(self.live,second,self.sha,self.size)
        self.assertTrue(second.samefile(self.first))
        self.assertEqual(self.writer.stats(),dict(shared_files=1,shared_bytes=self.size,new_file_bytes=0))
        self.first.unlink()
        self.live.write_bytes(b'modified')
        self.assertEqual(b.digest(second),self.sha)

    def test_space_estimate_counts_new_digest_once(self):
        self.assertEqual(self.writer.estimate([(self.sha,self.size),('x',150),('x',150)]),150)

    def test_corrupt_shared_content_rejected(self):
        self.first.write_bytes(b'Z'*self.size)
        with self.assertRaises(ValueError):
            self.writer.put(self.live,self.root/'new',self.sha,self.size)
        self.assertFalse((self.root/'new').exists())

    def test_changed_index_rejected(self):
        self.manifest.write_text('{}')
        with self.assertRaises(ValueError):
            self.writer.index(self.manifest.parent,self.expected)

    def test_cross_device_copy(self):
        dest=self.root/'new'
        import errno
        with mock.patch('os.link',side_effect=OSError(errno.EXDEV,'different devices')):
            self.writer.put(self.live,dest,self.sha,self.size)
        self.assertFalse(dest.samefile(self.first))
        self.assertEqual(self.writer.shared,0)
        self.assertEqual(b.digest(dest),self.sha)

    def test_live_hardlink_rejected(self):
        self.first.unlink()
        os.link(self.live,self.first)
        with self.assertRaises(ValueError):
            self.writer.put(self.live,self.root/'new',self.sha,self.size)

    def test_existing_plan(self):
        with override_settings(RUNTIME=self.root):
            plan=dict(time='03:00',enabled=True,daily=7,weekly=4,monthly=12)
            b.save(dict(policy=plan,revision=5,done='2026-12-21'))
            result=b.state()
            self.assertEqual(result['policy'],{**plan,'mode':'incremental'})
            self.assertEqual(result['done'],'2026-12-21')
            self.assertEqual(result['revision'],5)
            self.assertEqual(b.policy({**plan,'mode':'full'})['mode'],'full')
            with self.assertRaises(ValueError):
                b.policy({**plan,'mode':'invalid'})
