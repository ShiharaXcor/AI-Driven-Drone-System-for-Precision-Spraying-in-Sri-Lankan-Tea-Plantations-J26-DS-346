import hashlib
import io

import pytest

from src.storage import LocalStorage


def test_save_and_read(tmp_path):
    s = LocalStorage(tmp_path)
    size, sha = s.save_bytes("missions/1/a.txt", b"hello")
    assert (size, sha) == (5, hashlib.sha256(b"hello").hexdigest())
    assert s.read_bytes("missions/1/a.txt") == b"hello"
    assert s.exists("missions/1/a.txt")


def test_save_stream_large_file(tmp_path):
    data = b"x" * (3 * 1024 * 1024 + 5)          # bigger than one 1 MB chunk
    size, sha = LocalStorage(tmp_path).save_stream("v/big.mp4", io.BytesIO(data))
    assert size == len(data) and sha == hashlib.sha256(data).hexdigest()
    assert not list(tmp_path.rglob("*.part"))     # temporary file cleaned up


@pytest.mark.parametrize("bad", ["../escape.txt", "a/../../escape.txt", "/etc/passwd", ""])
def test_keys_cannot_leave_storage(tmp_path, bad):
    with pytest.raises(ValueError):
        LocalStorage(tmp_path).path(bad)


def test_delete(tmp_path):
    s = LocalStorage(tmp_path)
    s.save_bytes("a/b.txt", b"1")
    s.delete("a/b.txt")
    assert not s.exists("a/b.txt")