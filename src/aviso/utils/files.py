"""Private files, bounded reads, locks, and atomic replacement."""

from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

from aviso.errors import AvsError


def private_dir(path: Path) -> None:
    if not path.parent.exists():
        private_dir(path.parent)
    try:
        path.mkdir(mode=0o700, exist_ok=True)
        info = path.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid():
            raise AvsError("Direktori data bukan direktori privat milik pengguna ini.")
        path.chmod(0o700)
    except OSError as exc:
        raise AvsError("Tidak dapat menyiapkan direktori data privat.") from exc


def check_regular(path: Path, *, private: bool = True) -> os.stat_result:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
        raise AvsError("File data harus berupa file biasa milik pengguna ini.")
    if private and stat.S_IMODE(info.st_mode) & 0o077:
        raise AvsError(f"Izin {path.name} harus 0600; perbaiki dengan chmod 600.")
    return info


def read_private(path: Path, *, limit: int = 1_048_576) -> bytes:
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        fd = os.open(path, flags)
        with os.fdopen(fd, "rb") as handle:
            info = os.fstat(handle.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
                raise AvsError("File data bukan file biasa milik pengguna ini.")
            if stat.S_IMODE(info.st_mode) & 0o077:
                raise AvsError(f"Izin {path.name} harus 0600.")
            data = handle.read(limit + 1)
            if len(data) > limit:
                raise AvsError("File data melampaui batas ukuran.")
            return data
    except FileNotFoundError:
        raise
    except OSError as exc:
        raise AvsError(f"Tidak dapat membaca {path.name} dengan aman.") from exc


def atomic_write(path: Path, data: bytes, *, mode: int = 0o600) -> None:
    private_dir(path.parent)
    atomic_replace(path, data, mode=mode)


def atomic_replace(path: Path, data: bytes, *, mode: int) -> None:
    """Replace a file without changing permissions of an existing bin directory."""
    if path.is_symlink():
        raise AvsError("Tujuan penulisan tidak boleh berupa symlink.")
    fd, name = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), mode)
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink():
            raise AvsError("Tujuan penulisan berubah menjadi symlink.")
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def read_json(path: Path) -> dict:
    try:
        value = json.loads(read_private(path))
        if not isinstance(value, dict):
            raise ValueError
        return value
    except (ValueError, UnicodeError) as exc:
        raise AvsError(f"File {path.name} rusak; file asli dipertahankan.") from exc


def write_json(path: Path, value: dict) -> None:
    atomic_write(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


@contextmanager
def file_lock(path: Path) -> Iterator[None]:
    private_dir(path.parent)
    fd = os.open(path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise AvsError("File pengunci tidak aman.")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)
