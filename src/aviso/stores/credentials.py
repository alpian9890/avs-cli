"""Literal env data, never sourced or expanded as shell code."""

from __future__ import annotations

import json
import os

from aviso.errors import ConfigError
from aviso.utils.files import atomic_write, file_lock, read_private

KEYS = ("AVISO_EMAIL", "AVISO_PASSWORD")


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


def _write_credentials(paths, values: dict[str, str]) -> None:
    data = "# Data kredensial privat AVS; bukan script shell.\n"
    data += "".join(f"{key}={json.dumps(values[key], ensure_ascii=True)}\n" for key in KEYS)
    atomic_write(paths.data / "env", data.encode())


def ensure_credentials(paths) -> dict[str, str]:
    """Create empty defaults or complete legacy files without replacing values."""
    with file_lock(paths.data / ".lock"):
        stored = read_credentials(paths)
        if any(key not in stored for key in KEYS):
            stored = {key: stored.get(key, "") for key in KEYS}
            _write_credentials(paths, stored)
        return stored


def save_credentials(paths, email: str, password: str | None) -> None:
    # Deliberately do not retain an old account's password after switching account.
    values = {"AVISO_EMAIL": email, "AVISO_PASSWORD": password or ""}
    with file_lock(paths.data / ".lock"):
        _write_credentials(paths, values)


def _select_credentials(stored, environment, *, email=None, password=None):
    if email is not None:
        selected_email, email_source = email, "flag" if email else None
    elif environment.get("AVISO_EMAIL"):
        selected_email, email_source = environment["AVISO_EMAIL"], "environment"
    else:
        selected_email = stored.get("AVISO_EMAIL") or None
        email_source = "file" if selected_email else None
    selected_password, password_source = password, "flag" if password else None
    if selected_password is None and selected_email:
        for values, source in ((environment, "environment"), (stored, "file")):
            if values.get("AVISO_EMAIL") == selected_email and values.get("AVISO_PASSWORD"):
                selected_password, password_source = values["AVISO_PASSWORD"], source
                break
    return selected_email, selected_password, email_source, password_source


def credential_pair(paths, *, email: str | None = None, password: str | None = None,
                    environment: dict | None = None) -> tuple[str | None, str | None]:
    env = os.environ if environment is None else environment
    stored = read_credentials(paths)
    return _select_credentials(stored, env, email=email, password=password)[:2]


def credential_status(paths, *, environment: dict | None = None) -> dict:
    """Return only fixed masks and presence/source information for public output."""
    env = os.environ if environment is None else environment
    stored = ensure_credentials(paths)
    email, password, email_source, password_source = _select_credentials(stored, env)

    def masked(value):
        return {"is_set": bool(value), "value": "********" if value else ""}

    return {
        "file": str(paths.data / "env"),
        "stored": {key: masked(stored[key]) for key in KEYS},
        "environment": {key: masked(env.get(key)) for key in KEYS},
        "effective": {
            "AVISO_EMAIL": {**masked(email), "source": email_source},
            "AVISO_PASSWORD": {**masked(password), "source": password_source},
        },
        "ready": bool(email and password),
    }
