"""Self-installation, owner detection, verified backup, and uninstall."""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from aviso import __version__
from aviso.config import ensure_config, read_config
from aviso.errors import AvsError
from aviso.paths import RuntimePaths
from aviso.stores.credentials import ensure_credentials
from aviso.utils.files import check_regular, file_lock, private_dir, read_json, write_json


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


@dataclass(frozen=True)
class Executable:
    path: Path
    packaged: bool


def resolve_executable() -> Executable:
    main = sys.modules.get("__main__")
    compiled = hasattr(main, "__compiled__")
    frozen = bool(getattr(sys, "frozen", False))
    if compiled:
        # Nuitka onefile preserves the original outer executable in argv[0].
        candidate = sys.argv[0]
        resolved = shutil.which(candidate) if "/" not in candidate else candidate
        return Executable(Path(resolved or candidate).absolute().resolve(), True)
    if frozen:
        return Executable(Path(sys.executable).resolve(), True)
    return Executable(Path(__file__).parents[1] / "__main__.py", False)


def install_plan(paths: RuntimePaths, executable: Executable | None = None) -> dict:
    source = resolve_executable() if executable is None else executable
    return {
        "owner": paths.username, "uid": paths.uid,
        "role": "root" if paths.is_root else "non-root",
        "source": str(source.path), "mode": "binary" if source.packaged else "python-source",
        "binary": str(paths.binary), "dir": str(paths.data),
        "config": str(paths.config), "version": __version__,
    }


def load_metadata(paths: RuntimePaths) -> dict | None:
    try:
        metadata = read_json(paths.data / "install.json")
    except FileNotFoundError:
        return None
    if metadata.get("application") != "avs" or metadata.get("schema_version") != 1:
        raise AvsError("Metadata instalasi AVS tidak valid.")
    return metadata


def validate_target(paths: RuntimePaths, metadata: dict | None) -> bool:
    """Only an owned binary matching this installation record may be removed."""
    target = paths.binary
    if target.is_symlink() or paths.bin_dir.is_symlink():
        raise AvsError("Lokasi binary AVS tidak boleh berupa symlink.")
    if not target.exists():
        return False
    check_regular(target, private=False)
    if metadata is None or metadata.get("binary") != str(target):
        raise AvsError("Binary tujuan bukan instalasi AVS yang dapat diverifikasi.")
    if metadata.get("sha256") != digest(target):
        raise AvsError("Binary terpasang berubah; hentikan agar file lain tidak terhapus.")
    return True


def _copy_binary(source: Path, target: Path, expected_digest: str) -> None:
    fd, name = tempfile.mkstemp(prefix=".avs-install-", dir=target.parent)
    temporary = Path(name)
    try:
        with os.fdopen(fd, "wb") as output, source.open("rb") as incoming:
            os.fchmod(output.fileno(), 0o755)
            shutil.copyfileobj(incoming, output, length=262_144)
            output.flush()
            os.fsync(output.fileno())
        if digest(temporary) != expected_digest:
            raise AvsError("Binary sumber berubah selama proses penyalinan.")
        if target.is_symlink():
            raise AvsError("Tujuan instalasi berubah menjadi symlink.")
        os.replace(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def install_self(paths: RuntimePaths, *, dry_run: bool = False,
                 executable: Executable | None = None, initialize_user_agent=None) -> dict:
    source = resolve_executable() if executable is None else executable
    result = install_plan(paths, source)
    result["dry_run"] = dry_run
    if dry_run:
        return result
    if not source.packaged:
        raise AvsError("Self-install memerlukan binary dari GitHub Actions. Source hanya mendukung install --dry-run.")
    if source.path.is_symlink() or not source.path.is_file():
        raise AvsError("Executable distribusi tidak ditemukan.")
    with source.path.open("rb") as handle:
        if handle.read(4) != b"\x7fELF":
            raise AvsError("Sumber instalasi harus berupa binary Linux ELF.")
    if paths.bin_dir.is_symlink():
        raise AvsError("Direktori binary tidak boleh berupa symlink.")
    read_config(paths)  # Invalid existing configuration must not be overwritten.
    ensure_config(paths)
    ensure_credentials(paths)
    if initialize_user_agent is not None:
        result.update(initialize_user_agent())
    with file_lock(paths.data / ".lock"):
        metadata = load_metadata(paths)
        source_digest = digest(source.path)
        if paths.binary.exists() or paths.binary.is_symlink():
            if paths.binary.is_symlink():
                raise AvsError("Tujuan binary tidak boleh berupa symlink.")
            check_regular(paths.binary, private=False)
            if digest(paths.binary) != source_digest:
                validate_target(paths, metadata)
        paths.bin_dir.mkdir(mode=0o755, parents=True, exist_ok=True)
        if source.path.resolve() != paths.binary.resolve():
            _copy_binary(source.path, paths.binary, source_digest)
        else:
            paths.binary.chmod(0o755)
        write_json(paths.data / "install.json", {
            "schema_version": 1, "application": "avs", "version": __version__,
            "installed_by_user": paths.username, "installed_by_uid": paths.uid,
            "installed_by_gid": os.getegid(), "installed_at": utc_now(),
            "binary": str(paths.binary), "home": str(paths.home),
            "config_dir": str(paths.data), "source": str(source.path),
            "mode": "binary", "sha256": source_digest,
        })
    result["in_path"] = str(paths.bin_dir) in os.environ.get("PATH", "").split(os.pathsep)
    return result


def create_backup(paths: RuntimePaths, output: Path | None = None) -> Path:
    data = paths.data
    if not data.exists() or data.is_symlink():
        raise AvsError("Direktori data AVS tidak tersedia untuk backup.")
    if output is None:
        directory = paths.home / ".aviso-backups"
        private_dir(directory)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        output = directory / f"aviso-{stamp}-{os.urandom(4).hex()}.tar.gz"
    else:
        output = output.expanduser().absolute()
        if not output.parent.exists():
            private_dir(output.parent)
    if output.is_symlink() or output.exists():
        raise AvsError("Tujuan backup sudah ada atau berupa symlink.")
    if output.resolve().is_relative_to(data.resolve()):
        raise AvsError("Backup harus berada di luar direktori yang akan dihapus.")
    files: list[tuple[Path, str, str]] = []
    for entry in sorted(data.rglob("*")):
        if entry.is_symlink():
            raise AvsError("Backup dibatalkan: ditemukan symlink dalam direktori data.")
        if entry.is_file() and not entry.name.endswith(".lock"):
            name = entry.relative_to(data).as_posix()
            files.append((entry, name, digest(entry)))
        elif not entry.is_file() and not entry.is_dir():
            raise AvsError("Backup hanya mendukung file biasa dan direktori.")
    fd, name = tempfile.mkstemp(prefix=".aviso-backup-", dir=output.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            os.fchmod(stream.fileno(), 0o600)
            with tarfile.open(fileobj=stream, mode="w:gz", dereference=False) as archive:
                for entry, relative, _checksum in files:
                    archive.add(entry, arcname=f".aviso/{relative}", recursive=False)
                manifest = json.dumps({"application": "avs", "version": __version__,
                    "files": {name: checksum for _, name, checksum in files}}).encode()
                item = tarfile.TarInfo("backup-manifest.json")
                item.size, item.mode = len(manifest), 0o600
                archive.addfile(item, io.BytesIO(manifest))
            stream.flush()
            os.fsync(stream.fileno())
        with gzip.open(temp, "rb") as compressed:
            while compressed.read(262_144):
                pass
        with tarfile.open(temp, "r:gz") as archive:
            for _entry, relative, expected in files:
                restored = archive.extractfile(f".aviso/{relative}")
                if restored is None or hashlib.file_digest(restored, "sha256").hexdigest() != expected:
                    raise AvsError("Verifikasi backup gagal; uninstall dibatalkan.")
        os.link(temp, output)  # Fail instead of overwriting an existing backup.
        return output
    finally:
        temp.unlink(missing_ok=True)


def uninstall_self(paths: RuntimePaths, *, backup: bool = False,
                   backup_path: Path | None = None, keep_data: bool = False) -> dict:
    if paths.data.is_symlink():
        raise AvsError("Direktori data tidak boleh berupa symlink.")
    # Validate before creating a lock or removing anything.
    metadata = load_metadata(paths)
    installed = validate_target(paths, metadata)
    if not installed and not paths.data.exists():
        return {"binary_removed": False, "data_removed": False, "backup": None}
    with file_lock(paths.data / ".lock"):
        metadata = load_metadata(paths)
        installed = validate_target(paths, metadata)
        archive = create_backup(paths, backup_path) if backup or backup_path else None
        if installed:
            paths.binary.unlink()
        removed_data = not keep_data
        if removed_data:
            try:
                shutil.rmtree(paths.data)
            except OSError as exc:
                raise AvsError("Binary sudah dihapus; sebagian data AVS belum berhasil dihapus.") from exc
        else:
            (paths.data / "install.json").unlink(missing_ok=True)
    return {"binary_removed": installed, "data_removed": removed_data,
            "backup": str(archive) if archive else None}
