"""Literal env data, never sourced or expanded as shell code."""

from __future__ import annotations

import json
import os

from aviso.errors import ConfigError
from aviso.utils.files import atomic_write, file_lock, read_private

KEYS = {"AVISO_EMAIL", "AVISO_PASSWORD"}


def read_credentials(paths) -> dict[str, str]:
    try:
        text = read_private(paths.data / "env", limit=65_536).decode()
    except FileNotFoundError:
        return {}
    except UnicodeError as exc:
        raise ConfigError("Encoding file env tidak valid; isi credential tidak ditampilkan.") from exc
    result = {}
    try:
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            key, separator, value = line.partition("=")
            key, value = key.strip(), value.strip()
            if not separator or key not in KEYS:
                raise ValueError
            if value.startswith('"'):
                value = json.loads(value)
            elif value.startswith("'"):
                if len(value) < 2 or not value.endswith("'"):
                    raise ValueError
                value = value[1:-1]
            if not isinstance(value, str) or key in result:
                raise ValueError
            result[key] = value
    except (ValueError, UnicodeError) as exc:
        raise ConfigError("File env harus berisi key AVISO yang dikenal dan nilai literal.") from exc
    return result


def save_credentials(paths, email: str, password: str | None) -> None:
    # Deliberately do not retain an old account's password after switching account.
    values = {"AVISO_EMAIL": email}
    if password is not None:
        values["AVISO_PASSWORD"] = password
    data = "# Data kredensial privat AVS; bukan script shell.\n"
    data += "".join(f"{key}={json.dumps(value, ensure_ascii=True)}\n" for key, value in values.items())
    with file_lock(paths.data / ".lock"):
        atomic_write(paths.data / "env", data.encode())


def credential_pair(paths, *, email: str | None = None, password: str | None = None,
                    environment: dict | None = None) -> tuple[str | None, str | None]:
    env = os.environ if environment is None else environment
    stored = read_credentials(paths)
    selected_email = email or env.get("AVISO_EMAIL") or stored.get("AVISO_EMAIL")
    selected_password = password
    if selected_password is None and selected_email:
        if env.get("AVISO_EMAIL") == selected_email:
            selected_password = env.get("AVISO_PASSWORD")
        if selected_password is None and stored.get("AVISO_EMAIL") == selected_email:
            selected_password = stored.get("AVISO_PASSWORD")
    return selected_email, selected_password
