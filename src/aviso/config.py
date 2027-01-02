"""Validated settings; secrets are never accepted in TOML."""

from __future__ import annotations

import copy
import json
import math
import os
import tomllib
from dataclasses import dataclass
from typing import Any, Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aviso.browser import DEFAULT_USER_AGENT, cached_version
from aviso.errors import ConfigError
from aviso.paths import RuntimePaths
from aviso.utils.files import atomic_write, file_lock, read_private

DEFAULTS: dict[str, Any] = {
    "schema_version": 1,
    "http": {
        "user_agent": DEFAULT_USER_AGENT, "prefer_ipv4": True, "ipv6_fallback": True,
        "keep_alive": True, "keep_alive_idle_seconds": 30.0,
        "dns_cache_ttl_seconds": 300, "connect_timeout_seconds": 5.0,
        "read_timeout_seconds": 15.0, "get_retries": 1, "retry_backoff_seconds": 0.5,
    },
    "ui": {
        "spinner": True, "spinner_interval_ms": 100, "color": "auto",
        "show_net_usage": True, "good_max_seconds": 2.0, "medium_max_seconds": 5.0,
    },
    "usage": {"timezone": "Asia/Jakarta", "retention_days": 30},
    "tasks": {"retry_empty_seconds": 20},
}


def validate_user_agent(value: str) -> str:
    if not isinstance(value, str):
        raise ConfigError("User-agent harus berupa teks.")
    cleaned = value.strip(" ")
    if not cleaned or len(cleaned) > 1024 or any(not 32 <= ord(c) <= 126 for c in cleaned):
        raise ConfigError("User-agent harus ASCII printable, 1–1024 byte, tanpa karakter kontrol.")
    return cleaned


def validate(raw: dict) -> dict:
    result = copy.deepcopy(DEFAULTS)
    if set(raw) - set(DEFAULTS) or type(raw.get("schema_version", 1)) is not int or raw.get("schema_version", 1) != 1:
        raise ConfigError("Schema/key konfigurasi belum didukung.")
    for section in ("http", "ui", "usage", "tasks"):
        values = raw.get(section, {})
        if not isinstance(values, dict) or set(values) - set(DEFAULTS[section]):
            raise ConfigError(f"Key konfigurasi [{section}] tidak valid.")
        for key, value in values.items():
            default = DEFAULTS[section][key]
            if isinstance(default, bool):
                valid = isinstance(value, bool)
            elif isinstance(default, (int, float)):
                valid = type(value) in (int, float) and math.isfinite(value)
                if isinstance(default, int):
                    valid = valid and type(value) is int
            else:
                valid = isinstance(value, str)
            if not valid:
                raise ConfigError(f"Tipe konfigurasi {section}.{key} tidak valid.")
            result[section][key] = value
    http, ui, usage = result["http"], result["ui"], result["usage"]
    http["user_agent"] = DEFAULT_USER_AGENT if http["user_agent"] == "auto" else validate_user_agent(http["user_agent"])
    for key in ("connect_timeout_seconds", "read_timeout_seconds", "keep_alive_idle_seconds"):
        if not 0 < http[key] <= 300:
            raise ConfigError(f"http.{key} harus lebih dari 0 dan maksimal 300.")
    if not 0 <= http["dns_cache_ttl_seconds"] <= 3600 or not 0 <= http["get_retries"] <= 2:
        raise ConfigError("TTL DNS atau jumlah retry GET di luar batas.")
    if not 0 <= http["retry_backoff_seconds"] <= 10:
        raise ConfigError("Backoff retry di luar batas.")
    if not 50 <= ui["spinner_interval_ms"] <= 1000 or ui["color"] not in ("auto", "always", "never"):
        raise ConfigError("Interval spinner atau mode warna tidak valid.")
    if not 0 < ui["good_max_seconds"] < ui["medium_max_seconds"] <= 300:
        raise ConfigError("Ambang warna harus 0 < hijau < kuning <= 300 detik.")
    if not 1 <= usage["retention_days"] <= 365:
        raise ConfigError("Retensi usage harus 1–365 hari.")
    if not 1 <= result["tasks"]["retry_empty_seconds"] <= 86400:
        raise ConfigError("tasks.retry_empty_seconds harus 1–86400.")
    zone = usage["timezone"]
    if zone not in ("UTC", "Asia/Jakarta"):
        try:
            ZoneInfo(zone)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError("Timezone usage tidak tersedia pada sistem ini.") from exc
    if not zone or zone.startswith("/") or any(p in ("", ".", "..") for p in zone.split("/")):
        raise ConfigError("Timezone usage tidak valid.")
    return result


def read_config(paths: RuntimePaths) -> dict:
    try:
        raw = tomllib.loads(read_private(paths.config, limit=65_536).decode())
    except FileNotFoundError:
        return {}
    except (tomllib.TOMLDecodeError, UnicodeError) as exc:
        raise ConfigError("config.toml tidak valid; perbaiki file tanpa menghapus data akun.") from exc
    validate(raw)
    return raw


def render_config(raw: dict) -> bytes:
    validate(raw)
    lines = ["# Konfigurasi AVS; kredensial disimpan terpisah di env.", "schema_version = 1", ""]
    for section in ("http", "ui", "usage", "tasks"):
        lines.append(f"[{section}]")
        for key, value in raw.get(section, {}).items():
            if isinstance(value, bool):
                encoded = "true" if value else "false"
            else:
                encoded = json.dumps(value, ensure_ascii=True, allow_nan=False)
            lines.append(f"{key} = {encoded}")
        lines.append("")
    data = "\n".join(lines).encode()
    expected = {"schema_version": 1, **{s: raw.get(s, {}) for s in ("http", "ui", "usage", "tasks")}}
    if tomllib.loads(data.decode()) != expected:
        raise ConfigError("Konfigurasi gagal divalidasi sebelum ditulis.")
    return data


def ensure_config(paths: RuntimePaths) -> None:
    with file_lock(paths.data / ".lock"):
        if paths.config.exists() or paths.config.is_symlink():
            read_config(paths)
        else:
            template = copy.deepcopy(DEFAULTS)
            template["http"]["user_agent"] = "auto"
            atomic_write(paths.config, render_config(template))


def set_user_agent(paths: RuntimePaths, value: str | None) -> None:
    if value is not None:
        value = validate_user_agent(value)
    with file_lock(paths.data / ".lock"):
        raw = read_config(paths)
        raw.setdefault("http", {})
        if value is None:
            raw["http"].pop("user_agent", None)
        else:
            raw["http"]["user_agent"] = value
        atomic_write(paths.config, render_config(raw))


@dataclass(frozen=True)
class Settings:
    paths: RuntimePaths
    values: dict
    user_agent_source: str

    @property
    def http(self) -> dict:
        return self.values["http"]

    @property
    def ui(self) -> dict:
        return self.values["ui"]

    @property
    def usage(self) -> dict:
        return self.values["usage"]

    @property
    def user_agent(self) -> str:
        return self.http["user_agent"]


def load_settings(paths: RuntimePaths, *, user_agent: str | None = None,
                  env: Mapping[str, str] | None = None) -> Settings:
    raw = read_config(paths)
    values = validate(raw)
    configured = raw.get("http", {}).get("user_agent")
    source = "default" if configured in (None, "auto") else "config.toml"
    if source == "default":
        values["http"]["user_agent"] = cached_version(paths).user_agent
    override = (os.environ if env is None else env).get("AVISO_USER_AGENT")
    if override is not None:
        values["http"]["user_agent"] = validate_user_agent(override)
        source = "AVISO_USER_AGENT"
    if user_agent is not None:
        values["http"]["user_agent"] = validate_user_agent(user_agent)
        source = "CLI"
    return Settings(paths, values, source)
