"""Streamed upload storage under upload_dir(): bytes are written unchanged, never read whole into memory."""

import hashlib
import logging
import uuid
from pathlib import Path
from typing import Literal, NamedTuple

from fastapi import UploadFile

from app.config import upload_dir
from app.errors import ApiError

log = logging.getLogger(__name__)

CHUNK = 1024 * 1024
MAGIC = {
    "jpeg": (b"\xff\xd8\xff",),
    "tiff": (b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+"),  # TIFF and BigTIFF, both byte orders
}


class StoredFile(NamedTuple):
    rel_path: str
    sha256: str
    size_bytes: int


async def save_upload(file: UploadFile, sub: str, ext: str, max_bytes: int,
                      kinds: set[Literal["jpeg", "tiff"]]) -> StoredFile:
    magics = tuple(m for k in kinds for m in MAGIC[k])
    path = upload_dir(sub) / f"{uuid.uuid4().hex}{ext}"
    rel = f"{sub}/{path.name}"
    digest, size = hashlib.sha256(), 0
    try:
        with open(path, "wb") as out:
            while chunk := await file.read(CHUNK):
                if size == 0 and not chunk.startswith(magics):
                    raise ApiError(415, "Jenis file tidak didukung", "unsupported_file")
                size += len(chunk)
                if size > max_bytes:
                    raise ApiError(413, f"Ukuran file melebihi batas {max_bytes // (1024 * 1024)} MB", "file_too_large")
                digest.update(chunk)
                out.write(chunk)
        if size == 0:
            raise ApiError(415, "Jenis file tidak didukung", "unsupported_file")
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return StoredFile(rel, digest.hexdigest(), size)


def resolve(rel_path: str) -> Path:
    root = upload_dir().resolve()
    try:
        path = (root / rel_path).resolve()  # "C:/x" replaces root, "D:foo" is drive-relative: both land outside root
        inside = path.is_relative_to(root)
    except (OSError, ValueError):
        inside = False
    if not inside or not path.is_file():
        raise ApiError(404, "File tidak ditemukan", "not_found")
    return path


def remove_quietly(rel_path: str | None) -> None:
    if not rel_path:
        return
    try:
        resolve(rel_path).unlink(missing_ok=True)
    except (ApiError, OSError):
        log.warning("Gagal menghapus file simpanan", exc_info=True)
