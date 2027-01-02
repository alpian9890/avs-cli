"""Fetch public Android Stable metadata without AVISO cookies or credentials."""

from __future__ import annotations

import copy
import json
from dataclasses import replace
from datetime import datetime, timezone

from aviso.browser import (
    DEFAULT_USER_AGENT, VERSION_CACHE_NAME, VERSION_ORIGIN, VERSION_PATH, VERSION_URL,
    BrowserVersion, cached_version, valid_chrome_version,
)
from aviso.client import Client
from aviso.errors import AvsError, UnexpectedResponse
from aviso.utils.files import file_lock, write_json


def refresh_default_version(settings, tracker, progress, *, force: bool = False) -> BrowserVersion:
    previous = cached_version(settings.paths)
    if previous.source == "cache" and not force:
        return previous
    values = copy.deepcopy(settings.values)
    values["http"].update({
        "user_agent": DEFAULT_USER_AGENT, "connect_timeout_seconds": 3.0,
        "read_timeout_seconds": 5.0, "get_retries": 0,
    })
    public_settings = replace(settings, values=values, user_agent_source="default")
    # A new client means a new empty jar and a separate same-origin policy.
    public = Client(public_settings, tracker, progress, origin=VERSION_ORIGIN)
    try:
        response = public.request(VERSION_PATH)
        if response.status != 200 or len(response.body) > 65_536:
            raise UnexpectedResponse("Metadata versi Chrome tidak tersedia.")
        value = json.loads(response.body)
        versions = value.get("versions") if isinstance(value, dict) else None
        if not isinstance(versions, list) or not versions or not isinstance(versions[0], dict):
            raise ValueError
        entry = versions[0]
        version = entry.get("version")
        if not valid_chrome_version(version) or entry.get("name") != f"chrome/platforms/android/channels/stable/versions/{version}":
            raise ValueError
    except (AvsError, OSError, ValueError, TypeError):
        progress.warning(f"Versi Chrome Stable belum dapat diperbarui; memakai {previous.source} ({previous.version}).")
        return previous
    finally:
        public.close()
    checked_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    with file_lock(settings.paths.data / ".lock"):
        write_json(settings.paths.data / VERSION_CACHE_NAME, {
            "schema_version": 1, "platform": "android", "channel": "stable",
            "version": version, "checked_at": checked_at, "source_url": VERSION_URL,
        })
    return BrowserVersion(version, "live", checked_at)
