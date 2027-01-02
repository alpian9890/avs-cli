"""Active/pending cookie jars with account and user-agent binding."""

from __future__ import annotations

import hashlib
import http.cookiejar
import os
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from aviso.errors import AuthenticationRequired, AvsError, SessionExpired
from aviso.utils.files import atomic_write, file_lock, private_dir, read_json, read_private, write_json


def _cookie_bytes(jar: http.cookiejar.MozillaCookieJar, directory: Path) -> bytes:
    private_dir(directory)
    fd, name = tempfile.mkstemp(prefix=".cookie-save-", dir=directory)
    os.close(fd)
    try:
        jar.save(name, ignore_discard=True, ignore_expires=True)
        return read_private(Path(name))
    finally:
        Path(name).unlink(missing_ok=True)


def _load_jar(path: Path) -> http.cookiejar.MozillaCookieJar:
    read_private(path)  # Reject symlinks, public permissions, foreign ownership, and large files.
    jar = http.cookiejar.MozillaCookieJar(str(path))
    try:
        jar.load(ignore_discard=True, ignore_expires=False)
    except (OSError, ValueError) as exc:
        raise AuthenticationRequired("File sesi tidak valid; jalankan avs login.") from exc
    if not any(jar):
        raise SessionExpired("Cookie sesi sudah kedaluwarsa; login ulang diperlukan.")
    return jar


class SessionStore:
    def __init__(self, paths):
        self.paths = paths

    def descriptor_id(self) -> str:
        path = self.paths.data / "client.json"
        with file_lock(self.paths.data / ".lock"):
            try:
                value = read_json(path)
                identity = value.get("client_id")
                if not isinstance(identity, str) or len(identity) != 32 or any(c not in "0123456789abcdef" for c in identity):
                    raise AvsError("Identifier client tersimpan tidak valid.")
                return identity
            except FileNotFoundError:
                identity = uuid.uuid4().hex
                write_json(path, {"schema_version": 1, "client_id": identity})
                return identity

    def _names(self, pending: bool) -> tuple[Path, Path]:
        return (self.paths.data / ("pending-cookies.txt" if pending else "cookies.txt"),
                self.paths.data / ("pending-login.json" if pending else "account.json"))

    def save(self, jar, metadata: dict, *, pending: bool = False) -> None:
        cookies, account = self._names(pending)
        raw = _cookie_bytes(jar, self.paths.data)
        record = {**metadata, "schema_version": 1, "cookie_sha256": hashlib.sha256(raw).hexdigest()}
        with file_lock(self.paths.data / ".lock"):
            old = {}
            for path in (cookies, account):
                try:
                    old[path] = read_private(path)
                except FileNotFoundError:
                    old[path] = None
            try:
                atomic_write(cookies, raw)
                write_json(account, record)
            except Exception:
                for path, previous in old.items():
                    if previous is None:
                        path.unlink(missing_ok=True)
                    else:
                        atomic_write(path, previous)
                raise
            if not pending:
                for path in self._names(True):
                    path.unlink(missing_ok=True)

    def load(self, user_agent: str, *, pending: bool = False):
        cookies, account = self._names(pending)
        if not self.paths.data.exists():
            raise SessionExpired("Belum login; jalankan avs login.")
        with file_lock(self.paths.data / ".lock"):
            try:
                metadata = read_json(account)
                raw = read_private(cookies)
            except FileNotFoundError as exc:
                raise SessionExpired("Sesi tidak ditemukan; jalankan avs login.") from exc
            if metadata.get("cookie_sha256") != hashlib.sha256(raw).hexdigest():
                raise AuthenticationRequired("Cookie dan metadata sesi tidak cocok; login ulang diperlukan.")
            if metadata.get("auth_user_agent") != user_agent:
                raise SessionExpired("User-agent berubah; login ulang diperlukan.")
            if pending:
                try:
                    age = (datetime.now(timezone.utc) - datetime.fromisoformat(metadata["created_at"])).total_seconds()
                except (KeyError, ValueError, TypeError) as exc:
                    raise AuthenticationRequired("Metadata verifikasi tidak valid.") from exc
                if not 0 <= age <= 900:
                    raise AuthenticationRequired("Verifikasi pending kedaluwarsa; jalankan avs login.")
            return _load_jar(cookies), metadata

    def ua_match(self, user_agent: str) -> bool | None:
        try:
            metadata = read_json(self.paths.data / "account.json")
            return metadata.get("auth_user_agent") == user_agent
        except FileNotFoundError:
            return None
