import hashlib
import json
import os
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch
from uuid import uuid4
import zipfile
from cryptography.exceptions import InvalidTag
from scripts import backup_volumes as v


class Packages(unittest.TestCase):
    def setUp(self):
        root=Path('runtime/volume-tests').resolve()/uuid4().hex
        root.mkdir(parents=True)
        self.addCleanup(shutil.rmtree,root)
        self.root=root
        self.source=root/'source'
        self.source.mkdir()
        self.secret=os.urandom(24)
        files={}
        for name in sorted(v.REQUIRED):
            data=os.urandom(3107) if name!='secret.key' else self.secret
            (self.source/name).write_bytes(data)
            files[name]=dict(size=len(data),sha256=hashlib.sha256(data).hexdigest())
        self.m=dict(schema='rt.backup/1',files=files)
        self.out=self.root/'new.edmset'
        self.dest=root/'dest'
        self.dest.mkdir()
        with patch.object(v,'VOLUME',6000):
            v.write_set(self.source,self.m,self.secret,self.out)

    def test_reassemble_and_cross_volume_range(self):
        parts=v.members(self.out)
        self.assertGreater(len(parts),1)
        raw=b''.join(x.read_bytes() for x in parts)
        self.assertEqual(b''.join(v.read_range(parts,3000,9500)),raw[3000:9500])
        for i,part in enumerate(parts,1):
            shutil.copyfile(part,self.dest/('copy.edmbak.'+str(i).zfill(5)))
        self.assertEqual(v.decode(self.dest,self.secret)['files'],self.m['files'])

    def test_wrong_key(self):
        with self.assertRaises(InvalidTag):
            v.decode(self.out,os.urandom(32),self.dest)

    def test_missing_volume(self):
        v.members(self.out)[1].unlink()
        with self.assertRaises(ValueError):
            v.decode(self.out,self.secret)

    def test_order_and_authentication(self):
        p,q=v.members(self.out)[1:3]
        a,b=p.read_bytes(),q.read_bytes()
        p.write_bytes(b);q.write_bytes(a)
        with self.assertRaises((InvalidTag,ValueError)):
            v.decode(self.out,self.secret,self.dest)
        self.assertFalse((self.dest/'manifest.json').exists())

    def test_auth_end(self):
        raw=b''.join(p.read_bytes() for p in v.members(self.out))
        for data in [raw[:-1],raw+b'x',raw[:-1]+bytes([raw[-1]^1])]:
            path=self.root/'in.edmbak'
            path.write_bytes(data)
            with self.assertRaises((InvalidTag,ValueError)):
                v.decode(path,self.secret)

    def test_legacy(self):
        salt,nonce=os.urandom(16),os.urandom(12)
        archive=self.root/'old.zip'
        with zipfile.ZipFile(archive,'w') as z:
            z.writestr('manifest.json',json.dumps(self.m))
            for name in self.m['files']:
                z.write(self.source/name,name)
        path=self.root/'old.edmbak'
        path.write_bytes(v.LEGACY+salt+nonce+v.AESGCM(v.key(self.secret,salt,v.LEGACY)).encrypt(nonce,archive.read_bytes(),None))
        self.assertEqual(v.decode(path,self.secret,self.dest),self.m)

    def test_space(self):
        with patch.object(shutil,'disk_usage',return_value=unittest.mock.Mock(free=10)):
            with self.assertRaises(ValueError):
                v.decode(self.out,self.secret,self.dest)
