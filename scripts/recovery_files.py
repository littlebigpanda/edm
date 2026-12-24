"""Copy a verified recovery set into a NEW private, writable application runtime."""
from pathlib import Path
import os
import shutil
import tempfile
import uuid

def copy_recovery_files(source, target):
    source, target = Path(source), Path(target)
    if target.exists():
        raise FileExistsError('Recovery target must be new')
    target.mkdir(mode=0o777 if os.name == 'nt' else 0o700, parents=True)
    if (source / 'vault').is_dir():shutil.copytree(source / 'vault', target / 'vault', copy_function=shutil.copyfile)
    else:(target / 'vault').mkdir()
    shutil.copyfile(source / 'secret.key', target / 'secret.key')
    normalize_runtime_permissions(target)

def normalize_runtime_permissions(target):
    """Destination is owned by the restoring application user; never chmod the backup."""
    target = Path(target)
    vault = target / 'vault'
    # Windows inherits its workspace ACL. POSIX permissions must not be copied
    # from a read-only backup into the new application's owned directories.
    if os.name != 'nt':
        target.chmod(0o700)
        vault.chmod(0o700)
    for path in vault.rglob('*'):
        if path.is_symlink():
            raise ValueError('Recovery vault cannot contain symlinks')
        if path.is_dir():
            if os.name != 'nt':path.chmod(0o700)
        else:path.chmod(0o600)
    (target / 'secret.key').chmod(0o600)

def verify_runtime_writes(target):
    """Exercise exclusive hard-link storage in root and all recovered hash buckets."""
    target = Path(target)
    temporary = target / 'tmp'
    temporary.mkdir(mode=0o777 if os.name == 'nt' else 0o700, exist_ok=True)
    directories = [target / 'vault', *(path for path in (target / 'vault').iterdir() if path.is_dir())]
    with tempfile.NamedTemporaryFile(dir=temporary, delete=False) as stream:
        path = Path(stream.name)
        stream.write(b'synthetic restore write probe')
        stream.flush()
        os.fsync(stream.fileno())
    try:
        for directory in directories:
            probe = directory / ('.restore-probe-' + uuid.uuid4().hex)
            try:
                os.link(path, probe)
                if probe.read_bytes() != b'synthetic restore write probe':
                    raise OSError('Recovery write probe bytes differ')
            finally:
                probe.unlink(missing_ok=True)
    finally:
        path.unlink(missing_ok=True)
    return len(directories)
