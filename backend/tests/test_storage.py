import asyncio
import hashlib
import io

import pytest
from starlette.datastructures import UploadFile

from app.errors import ApiError
from app.services import storage

JPEG = b"\xff\xd8\xff\xe0" + bytes(range(256)) * 20


@pytest.fixture(autouse=True)
def tmp_storage(tmp_path, monkeypatch):
    def fake_upload_dir(sub=""):
        path = tmp_path / sub
        path.mkdir(parents=True, exist_ok=True)
        return path

    monkeypatch.setattr(storage, "upload_dir", fake_upload_dir)
    return tmp_path


def save(data, max_bytes=10_000_000, kinds=frozenset({"jpeg"})):
    return asyncio.run(storage.save_upload(UploadFile(file=io.BytesIO(data), filename="a.jpg"),
                                           "images", ".jpg", max_bytes, set(kinds)))


def test_save_upload_byte_identical(tmp_storage):
    data = JPEG * 300  # > 1 MiB: several chunks
    stored = save(data)
    assert (tmp_storage / stored.rel_path).read_bytes() == data
    assert stored.sha256 == hashlib.sha256(data).hexdigest() and stored.size_bytes == len(data)
    assert storage.resolve(stored.rel_path).read_bytes() == data


def test_save_upload_too_large_removes_partial(tmp_storage):
    with pytest.raises(ApiError) as e:
        save(JPEG * 300, max_bytes=1_100_000)  # fails on the 2nd chunk
    assert (e.value.status_code, e.value.code) == (413, "file_too_large")
    assert list((tmp_storage / "images").iterdir()) == []


def test_save_upload_wrong_magic(tmp_storage):
    with pytest.raises(ApiError) as e:
        save(b"\x89PNG\r\n\x1a\n" + b"0" * 100)
    assert (e.value.status_code, e.value.code) == (415, "unsupported_file")
    assert list((tmp_storage / "images").iterdir()) == []


def test_save_upload_accepts_tiff_kind():
    assert save(b"II*\x00" + b"0" * 50, kinds={"tiff"}).size_bytes == 54


@pytest.mark.parametrize("rel", ["../x", "C:/x", "D:foo", "images/../../x", "/etc/passwd"])
def test_resolve_rejects_escape(tmp_storage, rel):
    (tmp_storage.parent / "x").write_bytes(b"1")
    with pytest.raises(ApiError) as e:
        storage.resolve(rel)
    assert e.value.status_code == 404


def test_remove_quietly(tmp_storage):
    stored = save(JPEG)
    storage.remove_quietly(stored.rel_path)
    storage.remove_quietly(stored.rel_path)
    storage.remove_quietly(None)
    assert list((tmp_storage / "images").iterdir()) == []
