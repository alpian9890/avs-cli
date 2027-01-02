"""The fixed Pixel 8 Pro profile and a read-only Android Stable version cache."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone

from aviso.errors import AvsError
from aviso.utils.files import read_json

USER_AGENT_TEMPLATE = (
    "Mozilla/5.0 (Linux; Android 14; Pixel 8 Pro) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/{version} Mobile Safari/537.36"
)
# Android Stable verified against Google VersionHistory on 2027-01-02.
# This is an explicit offline fallback; runtime refresh never relies on its age.
BUNDLED_CHROME_VERSION = "160.0.8195.60"
VERSION_ORIGIN = "https://versionhistory.googleapis.com"
VERSION_PATH = "/v1/chrome/platforms/android/channels/stable/versions?pageSize=1&order_by=version%20desc"
VERSION_URL = VERSION_ORIGIN + VERSION_PATH
VERSION_CACHE_NAME = "browser-version.json"
VERSION_CACHE_SECONDS = 86_400
_VERSION = re.compile(r"[1-9][0-9]{0,5}(?:\.(?:0|[1-9][0-9]{0,5})){3}")


def valid_chrome_version(value) -> bool:
    return isinstance(value, str) and _VERSION.fullmatch(value) is not None


def pixel_user_agent(version: str) -> str:
    if not valid_chrome_version(version):
        raise ValueError("Invalid four-part Chrome version")
    return USER_AGENT_TEMPLATE.format(version=version)


DEFAULT_USER_AGENT = pixel_user_agent(BUNDLED_CHROME_VERSION)


@dataclass(frozen=True)
class BrowserVersion:
    version: str
    source: str
    checked_at: str | None = None

    @property
    def user_agent(self) -> str:
        return pixel_user_agent(self.version)


def cached_version(paths, *, now: datetime | None = None) -> BrowserVersion:
    """No network and no writes, including when the optional cache is absent/bad."""
    try:
        value = read_json(paths.data / VERSION_CACHE_NAME)
        if (value.get("schema_version") != 1 or value.get("platform") != "android"
                or value.get("channel") != "stable" or value.get("source_url") != VERSION_URL
                or not valid_chrome_version(value.get("version"))):
            raise ValueError
        checked = datetime.fromisoformat(value["checked_at"])
        if checked.tzinfo is None:
            raise ValueError
        age = ((now or datetime.now(timezone.utc)) - checked).total_seconds()
        if age < -300:
            raise ValueError
        return BrowserVersion(value["version"], "cache" if age < VERSION_CACHE_SECONDS else "stale-cache", value["checked_at"])
    except (OSError, AvsError, KeyError, TypeError, ValueError):
        return BrowserVersion(BUNDLED_CHROME_VERSION, "bundled")
