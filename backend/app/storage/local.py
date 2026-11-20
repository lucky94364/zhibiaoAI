"""Immutable local objects; publish before DB commit, deterministic replay after crash."""
import hashlib
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from app.services.common import DomainError

class LocalStorage:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def path(self, key):
        if not re.fullmatch(r'objects/[a-f0-9]{64}', key):
            raise DomainError('STORAGE_INVALID', '存储键无效', 503)
        path = self.root / key
        if path.resolve() != path or path.parent.is_symlink():
            raise DomainError('STORAGE_INVALID', '存储路径不安全', 503)
        return path

    def stage(self, stream, limit):
        self.root.mkdir(parents=True, exist_ok=True)
        temporary = NamedTemporaryFile(dir=self.root, prefix='.upload-', delete=False)
        path = Path(temporary.name)
        sha = hashlib.sha256()
        size = 0
        try:
            with temporary:
                while chunk := stream.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise DomainError('FILE_TOO_LARGE', '上传超过大小限制', 413)
                    sha.update(chunk)
                    temporary.write(chunk)
                temporary.flush()
                os.fsync(temporary.fileno())
            return path, sha.hexdigest()
        except BaseException:
            path.unlink(missing_ok=True)
            raise

    def publish(self, staged, key, sha):
        path = self.path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.link(staged, path)  # atomic, never overwrite even on replay
        except FileExistsError:
            pass
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != sha:
                raise DomainError('STORAGE_CORRUPTED', '原件指纹不一致，禁止覆盖', 503)
        descriptor = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)
        return path

    def download(self, key, sha):
        path = self.path(key)
        if not path.is_file():
            raise DomainError('STORAGE_MISSING', '已登记原件不可用', 503)
        with path.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != sha:
                raise DomainError('STORAGE_CORRUPTED', '原件指纹不一致', 503)
        return path
