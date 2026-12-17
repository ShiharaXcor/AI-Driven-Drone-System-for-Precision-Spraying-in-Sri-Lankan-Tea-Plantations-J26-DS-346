"""File storage for videos, .SRT files and images.

Files live under STORAGE_DIR. The database stores only the KEY: a relative
path with forward slashes, e.g. "missions/12/assets/flight01.mp4".
Moving STORAGE_DIR to another drive or server never breaks the database.
To switch to cloud storage later, only this file changes.
"""
import hashlib
import shutil
from pathlib import Path
from typing import BinaryIO

from src.config import STORAGE_DIR

CHUNK = 1024 * 1024  # 1 MB


class LocalStorage:
    def __init__(self, root: str | Path):
        self.root = Path(root).resolve()

    def path(self, key: str) -> Path:
        """Absolute path of a key. Refuses keys that try to leave the storage folder."""
        if not key or key.startswith(("/", "\\")):
            raise ValueError(f"Invalid storage key: {key!r}")
        full = (self.root / key).resolve()
        if not full.is_relative_to(self.root):
            raise ValueError(f"Storage key escapes the storage folder: {key!r}")
        return full

    def save_stream(self, key: str, stream: BinaryIO) -> tuple[int, str]:
        """Copy a (possibly huge) file in 1 MB chunks. Returns (size_bytes, sha256)."""
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_suffix(target.suffix + ".part")
        digest, size = hashlib.sha256(), 0
        with open(tmp, "wb") as out:
            while chunk := stream.read(CHUNK):
                out.write(chunk)
                digest.update(chunk)
                size += len(chunk)
        tmp.replace(target)            # appears only when complete
        return size, digest.hexdigest()

    def save_bytes(self, key: str, data: bytes) -> tuple[int, str]:
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        return len(data), hashlib.sha256(data).hexdigest()

    def read_bytes(self, key: str) -> bytes:
        return self.path(key).read_bytes()

    def exists(self, key: str) -> bool:
        return self.path(key).exists()

    def delete(self, key: str) -> None:
        p = self.path(key)
        if p.is_dir():
            shutil.rmtree(p)
        elif p.exists():
            p.unlink()


def get_storage() -> LocalStorage:
    return LocalStorage(STORAGE_DIR)